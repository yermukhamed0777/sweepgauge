"""All-pairs adaptive clearance over a synchronized piecewise-linear joint path."""

from __future__ import annotations

import csv
import hashlib
import json
import math
import tempfile
from collections import deque
from dataclasses import asdict, replace
from itertools import combinations, product
from pathlib import Path
from typing import Any

from .analysis import STATUS_FAIL, STATUS_SCREENED, STATUS_UNRESOLVED, TOOL_VERSION, _reliable_failure
from .errors import ConfigError, InputError, OutputError
from .geometry.occt import (
    OcctBackend,
    _enforce_precision_policy,
    _load_part,
    _occt,
    _write_step,
    backend_version,
)
from .geometry.protocol import ImportMetadata
from .mechanism import IDENTITY, Assembly, Link
from .model import (
    GEOMETRY_OVERLAP,
    THRESHOLD_ABOVE,
    THRESHOLD_BELOW,
    Measurement,
    classify_measurement,
    sanitize,
)
from .motion import Matrix4, apply_matrix

_PART_CACHE: dict[int, tuple[Assembly, Any, dict[str, Any], dict[str, ImportMetadata], list[dict[str, Any]]]] = {}


def _branches(links: dict[str, Link], a: str, b: str) -> dict[str, list[Link]]:
    """Cancel common rigid ancestors before bounding relative displacement."""

    def chain(k: str) -> list[Link]:
        result = []
        while True:
            node = links[k]
            result.append(node)
            if node.parent is None:
                return result[::-1]
            k = node.parent

    x, y = chain(a), chain(b)
    while x and y and x[0] is y[0]:
        x.pop(0)
        y.pop(0)
    return {a: x, b: y}


def _bound(
    branch: list[Link], meta: ImportMetadata, poses: dict[str, Matrix4], lo: float, hi: float
) -> float:
    # Replace joints from root to tip. Descendants are still at midpoint for each replacement.
    bounds = meta.aabb_mm
    corners = [
        apply_matrix(poses[meta.id], (p[0], p[1], p[2]))
        for p in product(*zip(bounds[:3], bounds[3:], strict=True))
    ]
    total = 0.0
    for link in branch:
        motion = link.motion
        if not motion:
            continue
        delta = abs(link.coordinate(hi) - link.coordinate(lo)) / 2
        if motion.kind == "prismatic":
            total += delta
        else:
            pivot = apply_matrix(poses[link.part.id], motion.origin_mm)
            radius = max(math.dist(pivot, p) for p in corners) + (meta.max_topology_tolerance_mm or 0) + 1e-6
            total += 2 * radius * math.sin(math.radians(min(delta, 180.0)) / 2)
    return total


def _placed(api: Any, solid: Any, mat: Matrix4) -> Any:
    if mat == IDENTITY:
        return solid
    tr = api["gp_Trsf"]()
    tr.SetValues(*(v for row in mat[:3] for v in row))
    return api["BRepBuilderAPI_Transform"](solid, tr, True).Shape()


def _clear(m: Measurement) -> bool:
    return (
        m.query_ok
        and m.trust_distance
        and not m.error_code
        and not m.volume_unresolved
        and m.gap_for_policy_mm is not None
        and m.threshold_state == THRESHOLD_ABOVE
    )


def _rank(m: Measurement) -> tuple[bool, bool, float, float, float]:
    return (
        not _reliable_failure(m),
        m.geometry_state != GEOMETRY_OVERLAP,
        -(m.common_volume_mm3 or 0),
        m.gap_for_policy_mm if m.gap_for_policy_mm is not None else math.inf,
        m.q,
    )


def _pair(
    model: Assembly, api: Any, solids: dict[str, Any], meta: dict[str, ImportMetadata], a: str, b: str
) -> dict[str, Any]:
    checks = model.checks
    precision = _enforce_precision_policy(meta[a], meta[b], checks.numerical_allowance_mm)
    branches = _branches({v.part.id: v for v in model.links}, a, b)
    samples: dict[float, Measurement] = {}

    def evaluate(t: float) -> Measurement:
        if t not in samples:
            poses = model.transforms(t)
            second = _placed(api, solids[b], poses[b])
            raw = OcctBackend.query(
                api,
                lambda: _placed(api, solids[a], poses[a]),
                second,
                t,
                f"p{len(samples) + 1:05d}",
                poses[a],
                min(meta[a].volume_mm3, meta[b].volume_mm3),
            )
            samples[t] = classify_measurement(raw, checks)
        return samples[t]

    # Seed every knot and each segment midpoint before spending the adaptive budget.
    for i in range(2 * model.segments + 1):
        evaluate(i / 2)
    queue = deque((float(i), float(i + 1), 0) for i in range(model.segments))
    leaves = []
    while queue:
        lo, hi, depth = queue.popleft()
        mid = (lo + hi) / 2
        ends = [samples[lo], samples[hi]]
        displacement = None
        lower = None
        if mid not in samples and len(samples) >= model.max_poses:
            state = STATUS_FAIL if any(map(_reliable_failure, ends)) else "BUDGET"
        else:
            center = evaluate(mid)
            observations = [*ends, center]
            if any(map(_reliable_failure, observations)):
                state = STATUS_FAIL
            elif not all(map(_clear, observations)):
                state = STATUS_UNRESOLVED
            else:
                poses = model.transforms(mid)
                displacement = sum(_bound(branch, meta[k], poses, lo, hi) for k, branch in branches.items())
                gap = center.gap_for_policy_mm
                assert gap is not None
                lower = gap - displacement - checks.numerical_allowance_mm
                if any(
                    abs(gap - float(m.gap_for_policy_mm or 0))
                    > displacement + 2 * checks.numerical_allowance_mm
                    for m in ends
                ):
                    state = "INCONSISTENT"
                elif lower > checks.required_gap_mm:
                    state = STATUS_SCREENED
                elif depth >= model.max_depth:
                    state = "DEPTH"
                else:
                    queue.extend([(lo, mid, depth + 1), (mid, hi, depth + 1)])
                    continue
        leaves.append(
            {
                "lo": lo,
                "hi": hi,
                "depth": depth,
                "state": state,
                "displacement_mm": displacement,
                "lower_mm": lower,
            }
        )
    ordered = [samples[t] for t in sorted(samples)]
    critical = min(ordered, key=_rank)
    status = (
        STATUS_FAIL
        if _reliable_failure(critical)
        else (STATUS_SCREENED if all(x["state"] == STATUS_SCREENED for x in leaves) else STATUS_UNRESOLVED)
    )

    return {
        "a": a,
        "b": b,
        "status": status,
        "critical": _record(critical),
        "witness_mm": critical.normalized()["witness"],
        "precision": precision,
        "evaluations": len(ordered),
        "samples": [_record(m) for m in ordered],
        "intervals": sorted(leaves, key=lambda x: x["lo"]),
    }


SHORT = "BUDGET_SHORTFALL"


def _prepare(model: Assembly) -> tuple[Any, dict[str, Any], dict[str, ImportMetadata], list[dict[str, Any]]]:
    """Load the fixed parts once so matched-pose evaluation stays cheap."""
    cached = _PART_CACHE.get(id(model))
    if cached is not None and cached[0] is model:
        return cached[1:]
    api = _occt()
    solids: dict[str, Any] = {}
    meta: dict[str, ImportMetadata] = {}
    links: list[dict[str, Any]] = []
    for link in model.links:
        key = link.part.id
        solids[key], meta[key] = _load_part(link.part, api)
        links.append(
            {
                "id": key,
                "parent": link.parent,
                "kind": link.motion.kind if link.motion else "fixed",
                "axis": link.motion.axis if link.motion else None,
                "origin_mm": link.motion.origin_mm if link.motion else None,
                "unit": link.motion.coordinate_unit if link.motion else None,
                "values": link.values,
                "sha256": link.part.digest,
                "tolerance": asdict(link.tolerance),
                "aabb_mm": meta[key].aabb_mm,
            }
        )
    _PART_CACHE[id(model)] = (model, api, solids, meta, links)
    return api, solids, meta, links


def pair_at(model: Assembly, a: str, b: str, t: float) -> dict[str, Any]:
    """Measure one pair at an arbitrary waypoint index without re-running the sweep."""
    _verify(model)
    if a == b or a not in {link.part.id for link in model.links} or b not in {link.part.id for link in model.links}:
        raise ConfigError("pair_at requires two distinct existing part IDs", location=f"{a}/{b}")
    api, solids, meta, _links = _prepare(model)
    precision = _enforce_precision_policy(meta[a], meta[b], model.checks.numerical_allowance_mm)
    poses = model.transforms(t)
    raw = OcctBackend.query(
        api,
        lambda: _placed(api, solids[a], poses[a]),
        _placed(api, solids[b], poses[b]),
        t,
        f"q{int(round(t * 1000)):06d}",
        poses[a],
        min(meta[a].volume_mm3, meta[b].volume_mm3),
    )
    measurement = classify_measurement(raw, model.checks)
    return {"t": t, **_record(measurement), "precision": precision}


def _stack(branch: list[Link], tip: Link, meta: ImportMetadata) -> list[dict[str, Any]]:
    """Replace errors root first, leaving downstream coordinates nominal.

    Walk backwards to bound reach across every waypoint segment. Rotation
    preserves distance to its pivot. Translation adds at most its full stroke
    from zero. A common rigid ancestor cancels, even for a parent-child pair.
    """
    terms: list[dict[str, Any]] = []
    if tip.tolerance.material_mm:
        terms.append(dict(part=tip.part.id, source="material", mm=tip.tolerance.material_mm))
    bounds = meta.aabb_mm
    corners = list(product(*zip(bounds[:3], bounds[3:], strict=True)))
    radius = (meta.max_topology_tolerance_mm or 0) + 1e-6
    pivot = None
    for node in reversed(branch):
        tol = node.tolerance
        if tol.mount_mm:
            terms.append(dict(part=node.part.id, source="mount", mm=tol.mount_mm))
        joint = node.motion
        if joint is None:
            continue
        if joint.kind == "prismatic":
            radius += max(map(abs, node.values))
            continue
        origin = joint.origin_mm
        radius += math.dist(pivot, origin) if pivot else max(math.dist(origin, c) for c in corners)
        pivot = origin
        if tol.index_deg:
            terms.append(
                dict(
                    part=node.part.id,
                    source="index",
                    radius_mm=radius,
                    mm=2 * radius * math.sin(math.radians(tol.index_deg) / 2),
                )
            )
    return terms


def _record(m: Measurement) -> dict[str, Any]:
    """Flatten one measurement into the stable record shape used by the CLI."""
    return {
        "t": m.q,
        "gap_mm": m.gap_for_policy_mm if m.query_ok and m.trust_distance else None,
        "volume_mm3": m.common_volume_mm3,
        "geometry": m.geometry_state,
        "threshold": m.threshold_state,
        "trusted": m.trust_distance and m.query_ok,
        "volume_unresolved": m.volume_unresolved,
        "error": m.error_code,
        "flags": list(m.quality_flags),
    }


def _assess(
    model: Assembly, api: Any, solids: dict[str, Any], meta: dict[str, ImportMetadata], a: str, b: str
) -> dict[str, Any]:
    links = {v.part.id: v for v in model.links}
    terms = [
        term for k, branch in _branches(links, a, b).items() for term in _stack(branch, links[k], meta[k])
    ]
    budget = math.fsum(x["mm"] for x in terms)
    target = model.checks.required_gap_mm + budget
    expanded = replace(model, checks=replace(model.checks, required_gap_mm=target))
    result = _pair(expanded, api, solids, meta, a, b)
    result["expanded_status"] = result["status"]
    nominal = result["status"]
    failures = []
    if budget and nominal != STATUS_SCREENED:
        base = _pair(model, api, solids, meta, a, b)
        nominal = base["status"]
        result["nominal_evidence"] = base
        result["evaluations"] += base["evaluations"]
        failures = [
            s["t"]
            for s in base["samples"]
            if s["trusted"] and (s["geometry"] == GEOMETRY_OVERLAP or s["threshold"] == THRESHOLD_BELOW)
        ]
        if nominal == STATUS_FAIL:
            result["status"] = STATUS_FAIL
            for key in ("critical", "witness_mm"):
                result[key] = base[key]
        elif result["status"] == STATUS_FAIL:
            result["status"] = SHORT if nominal == STATUS_SCREENED else STATUS_UNRESOLVED
    for leaf in result["intervals"]:
        state = leaf["state"]
        if budget and state == STATUS_FAIL:
            state = SHORT if nominal == STATUS_SCREENED else STATUS_UNRESOLVED
        leaf["heat"] = state
        leaf["margin_mm"] = leaf["lower_mm"] - target if state == STATUS_SCREENED else None
    if nominal == STATUS_FAIL and budget:
        for leaf in result["intervals"]:
            if any(leaf["lo"] <= t <= leaf["hi"] for t in failures):
                leaf.update(heat=STATUS_FAIL, margin_mm=None)
    margin = min(x["margin_mm"] for x in result["intervals"]) if result["status"] == STATUS_SCREENED else None
    result.update(nominal_status=nominal, budget_mm=budget, terms=terms, target_mm=target, margin_mm=margin)
    return result


def _verify(assembly: Assembly) -> None:
    for link in assembly.links:
        if hashlib.sha256(link.part.path.read_bytes()).hexdigest() != link.part.digest:
            raise InputError("STEP content changed after loading the assembly")


def analyze_assembly(
    model: Assembly, *, out: Path | None = None, surface: tuple[str, str] | None = None, level: int = 3
) -> dict[str, Any]:
    """Check every pair. An optional new folder receives the report and a representative STEP pose."""
    if out is not None:
        out = Path(out).absolute()
        if out.exists() or out.is_symlink():
            raise OutputError("Use a new assembly output directory")
    if surface is not None and (
        len(surface) != 2
        or len(set(surface)) != 2
        or not set(surface) <= {v.part.id for v in model.links}
        or type(level) is not int
        or not 0 <= level <= 5
    ):
        raise ConfigError("Supply two distinct assembly IDs and a surface level from 0 to 5")
    _verify(model)
    api = _occt()
    solids = {}
    meta = {}
    links = []
    for link in model.links:
        key = link.part.id
        solids[key], meta[key] = _load_part(link.part, api)
        links.append(
            {
                "id": key,
                "parent": link.parent,
                "kind": link.motion.kind if link.motion else "fixed",
                "axis": link.motion.axis if link.motion else None,
                "origin_mm": link.motion.origin_mm if link.motion else None,
                "unit": link.motion.coordinate_unit if link.motion else None,
                "values": link.values,
                "sha256": link.part.digest,
                "tolerance": asdict(link.tolerance),
                "aabb_mm": meta[key].aabb_mm,
            }
        )
    pairs = [_assess(model, api, solids, meta, a, b) for a, b in combinations(solids, 2)]
    _verify(model)
    count = {
        s: sum(p["status"] == s for p in pairs)
        for s in (STATUS_FAIL, SHORT, STATUS_UNRESOLVED, STATUS_SCREENED)
    }
    status, code = (
        (STATUS_FAIL, 1)
        if count[STATUS_FAIL]
        else (SHORT, 3)
        if count[SHORT]
        else (STATUS_UNRESOLVED, 3)
        if count[STATUS_UNRESOLVED]
        else (STATUS_SCREENED, 0)
    )
    selected = min(
        (p for p in pairs if p["status"] == status),
        key=lambda p: (
            p["critical"]["geometry"] != GEOMETRY_OVERLAP,
            -(p["critical"]["volume_mm3"] or 0),
            p["critical"]["gap_mm"] if p["critical"]["gap_mm"] is not None else math.inf,
        ),
    )
    t = selected["critical"]["t"]
    matrices = model.transforms(t)
    doc: dict[str, Any] = {
        "schema_version": 2,
        "command": "assembly",
        "name": model.name,
        "status": status,
        "exit_code": code,
        "tool": {"name": "sweepgauge", "version": TOOL_VERSION},
        "kernel": backend_version(),
        "checks": model.checks.normalized(),
        "segments": model.segments,
        "parts": links,
        "sampling": {"max_depth": model.max_depth, "max_poses_per_pair": model.max_poses},
        "pair_count": len(pairs),
        "counts": count,
        "evaluations": sum(p["evaluations"] for p in pairs),
        "representative": {"pair": [selected["a"], selected["b"]], "t": t, "transforms": matrices},
        "pairs": pairs,
    }
    if surface is not None:
        from .surface import sample_surface

        a, b = surface
        pair = next(p for p in pairs if {p["a"], p["b"]} == {a, b})
        at = pair["critical"]["t"]
        poses = model.transforms(at)
        fields = {
            k: sample_surface(solids[k], _placed(api, solids[j], poses[j]), poses[k], level)
            for k, j in ((a, b), (b, a))
        }
        doc["surface"] = dict(pair=surface, t=at, target_mm=pair["target_mm"], fields=fields)
    if out is not None:
        _write(model, doc, out, solids, api, matrices)
    return doc


def _write(
    model: Assembly,
    doc: dict[str, Any],
    out: Path,
    solids: dict[str, Any],
    api: Any,
    matrices: dict[str, Matrix4],
) -> None:
    from .reporting.assembly import render

    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as temp:
        folder = Path(temp) / "report"
        folder.mkdir()
        for k, solid in solids.items():
            _write_step(folder / "pose" / f"part-{k}.step", _placed(api, solid, matrices[k]))
        with (folder / "pairs.csv").open("w", encoding="utf8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(
                [
                    "a",
                    "b",
                    "status",
                    "evaluations",
                    "critical_t",
                    "gap_mm",
                    "volume_mm3",
                    "nominal",
                    "budget_mm",
                    "target_mm",
                    "margin_mm",
                ]
            )
            for p in doc["pairs"]:
                c = p["critical"]
                writer.writerow(
                    [
                        p["a"],
                        p["b"],
                        p["status"],
                        p["evaluations"],
                        c["t"],
                        c["gap_mm"],
                        c["volume_mm3"],
                        p["nominal_status"],
                        p["budget_mm"],
                        p["target_mm"],
                        p["margin_mm"],
                    ]
                )
        with (folder / "heatmap.csv").open("w", encoding="utf8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["a", "b", "lo", "hi", "heat", "target_mm", "lower_mm", "margin_mm"])
            for p in doc["pairs"]:
                for x in p["intervals"]:
                    writer.writerow(
                        [
                            p["a"],
                            p["b"],
                            x["lo"],
                            x["hi"],
                            x["heat"],
                            p["target_mm"],
                            x["lower_mm"],
                            x["margin_mm"],
                        ]
                    )
        if "surface" in doc:
            layer = doc["surface"]
            with (folder / "surface.csv").open("w", encoding="utf8", newline="") as f:
                writer = csv.writer(f)
                writer.writerow(["part", "patch", "t", "x_mm", "y_mm", "z_mm", "gap_mm", "target_mm"])
                for part, field in layer["fields"].items():
                    for i, sample in enumerate(field["samples"]):
                        writer.writerow(
                            [part, i, layer["t"], *sample["xyz_mm"], sample["gap_mm"], layer["target_mm"]]
                        )
        (folder / "report.html").write_text(render(model, doc, solids), encoding="utf8")
        (folder / "result.json").write_text(json.dumps(sanitize(doc), allow_nan=False), encoding="utf8")
        if out.exists() or out.is_symlink():
            raise OutputError("Assembly destination appeared during analysis")
        folder.rename(out)
