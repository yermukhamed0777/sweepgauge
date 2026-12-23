"""All-pairs adaptive clearance over a synchronized piecewise-linear joint path."""

from __future__ import annotations

import csv
import hashlib
import json
import math
import tempfile
from dataclasses import asdict, replace
from fractions import Fraction
from itertools import combinations, product
from pathlib import Path
from typing import Any

from .adaptive import (
    IntervalContext,
    IntervalDecision,
    run_adaptive_intervals,
    select_critical,
    split_interval,
    stop_interval,
)
from .analysis import STATUS_FAIL, STATUS_SCREENED, STATUS_UNRESOLVED, TOOL_VERSION
from .errors import ConfigError, InputError, OutputError
from .geometry.occt import (
    OcctBackend,
    _enforce_precision_policy,
    _load_part,
    _occt,
    _write_step,
    backend_version,
    certified_reach_radius,
    curved_reach_profile,
    reach_points,
)
from .geometry.protocol import ImportMetadata
from .mechanism import IDENTITY, Assembly, Link
from .model import (
    GEOMETRY_OVERLAP,
    THRESHOLD_ABOVE,
    THRESHOLD_BELOW,
    Measurement,
    classify_measurement,
    reliable_failure,
    sanitize,
)
from .motion import Matrix4, Point3, apply_matrix
from .parallel import parallel_map, validate_jobs, validate_timeout

_WORKER_STATE: tuple[Assembly, Any, dict[str, Any], dict[str, ImportMetadata], bool] | None = None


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


def _linear_apply(matrix: Matrix4, vector: Point3) -> Point3:
    return tuple(sum(matrix[i][j] * vector[j] for j in range(3)) for i in range(3))  # type: ignore[return-value]


def _linear_transpose_apply(matrix: Matrix4, vector: Point3) -> Point3:
    return tuple(sum(matrix[j][i] * vector[j] for j in range(3)) for i in range(3))  # type: ignore[return-value]


def _bound(
    branch: list[Link],
    meta: ImportMetadata,
    poses: dict[str, Matrix4],
    lo: Fraction,
    hi: Fraction,
    points: tuple[Point3, ...] | None = None,
    *,
    certified_axis_radius: Any | None = None,
) -> float:
    # Replace joints from root to tip. Descendants are still at midpoint for each replacement.
    # The radius at every joint is evaluated with the whole distal chain at its midpoint
    # pose, so the per-joint chord displacements can be summed by the triangle inequality.
    bounds = meta.aabb_mm
    matrix = poses[meta.id]
    corners = [
        apply_matrix(matrix, (p[0], p[1], p[2])) for p in product(*zip(bounds[:3], bounds[3:], strict=True))
    ]
    exact = [apply_matrix(matrix, p) for p in points] if points else None
    lo_q, hi_q = float(lo), float(hi)
    total = 0.0
    for link in branch:
        motion = link.motion
        if not motion:
            continue
        delta = abs(link.coordinate(hi_q) - link.coordinate(lo_q)) / 2
        if motion.kind == "prismatic":
            total += delta
        else:
            pivot = apply_matrix(poses[link.part.id], motion.origin_mm)
            corner_radius = max(math.dist(pivot, p) for p in corners)
            if exact:
                corner_radius = min(corner_radius, max(math.dist(pivot, p) for p in exact))
            if certified_axis_radius is not None:
                corner_radius = min(corner_radius, certified_axis_radius(poses, link, matrix, pivot))
            radius = corner_radius + (meta.max_topology_tolerance_mm or 0) + 1e-6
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


def _profiles(
    api: Any,
    solids: dict[str, Any],
    meta: dict[str, ImportMetadata],
    tight_bounds: bool,
    cache: dict[str, dict[str, Any]] | None,
) -> dict[str, dict[str, Any] | None]:
    result: dict[str, dict[str, Any] | None] = {}
    for key, shape in solids.items():
        if not tight_bounds or meta[key].bound_method == "conservative_hull":
            result[key] = None
            continue
        if cache is not None and key in cache:
            result[key] = cache[key]
            continue
        profile = curved_reach_profile(api, shape)
        if cache is not None:
            cache[key] = profile
        result[key] = profile
    return result


def _tight_method(meta: ImportMetadata, profile: dict[str, Any] | None) -> str:
    if meta.bound_method == "conservative_hull":
        return "conservative_hull"
    if profile is not None and profile.get("method") == "curved_certified":
        return "curved_certified"
    return "aabb_fallback"


def _pair(
    model: Assembly,
    api: Any,
    solids: dict[str, Any],
    meta: dict[str, ImportMetadata],
    a: str,
    b: str,
    *,
    tight_bounds: bool = False,
    profile_cache: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    checks = model.checks
    precision = dict(_enforce_precision_policy(meta[a], meta[b], checks.numerical_allowance_mm))
    reach = {key: reach_points(api, solids[key], meta[key], tight_bounds) for key in (a, b)}
    profiles = _profiles(api, solids, meta, tight_bounds, profile_cache)
    if tight_bounds:
        methods = {key: _tight_method(meta[key], profiles[key]) for key in (a, b)}
    else:
        methods = {key: "conservative_hull" if reach[key] else "aabb_corner" for key in (a, b)}
    precision["reach_bound_method"] = methods
    if tight_bounds:
        precision["reach_bound_fallback"] = {
            key: profile["fallback"] for key in (a, b) if (profile := profiles[key]) and profile["fallback"]
        }
    branches = _branches({v.part.id: v for v in model.links}, a, b)

    def evaluate(t: Fraction, ordinal: int) -> Measurement:
        q = float(t)
        poses = model.transforms(q)
        second = _placed(api, solids[b], poses[b])
        raw = OcctBackend.query(
            api,
            lambda: _placed(api, solids[a], poses[a]),
            second,
            q,
            f"p{ordinal:05d}",
            poses[a],
            min(meta[a].volume_mm3, meta[b].volume_mm3),
        )
        return classify_measurement(raw, checks)

    def bound(lo: Fraction, hi: Fraction, mid_key: Fraction, width: float) -> float:
        poses = model.transforms(float(mid_key))
        total = 0.0
        for k, branch in branches.items():
            certified = None
            if tight_bounds and methods[k] == "curved_certified":

                def certified(
                    mid_poses: dict[str, Matrix4],
                    link: Link,
                    tip_matrix: Matrix4,
                    pivot: Point3,
                    *,
                    key: str = k,
                    tip_meta: ImportMetadata = meta[k],
                    profile: dict[str, Any] | None = profiles[k],
                    base_matrix: Matrix4 = poses[k],
                ) -> float:
                    if base_matrix != tip_matrix:
                        return math.inf
                    motion = link.motion
                    assert motion is not None
                    world_axis = _linear_apply(mid_poses[link.part.id], motion.axis)
                    # Express the world axis line in the tip part's zero frame.
                    tx, ty, tz = tip_matrix[0][3], tip_matrix[1][3], tip_matrix[2][3]
                    rel = (pivot[0] - tx, pivot[1] - ty, pivot[2] - tz)
                    local_origin = _linear_transpose_apply(tip_matrix, rel)
                    local_axis = _linear_transpose_apply(tip_matrix, world_axis)
                    detail = certified_reach_radius(
                        api,
                        solids[key],
                        tip_meta.aabb_mm,
                        local_origin,
                        local_axis,
                        profile=profile,
                    )
                    return float(detail["bound_mm"])

            total += _bound(
                branch,
                meta[k],
                poses,
                lo,
                hi,
                reach.get(k),
                certified_axis_radius=certified,
            )
        return total

    def classify(context: IntervalContext[Measurement]) -> IntervalDecision[dict[str, Any]]:
        depth = context.depth
        assert context.lo_sample is not None and context.hi_sample is not None
        ends = [context.lo_sample, context.hi_sample]
        center = context.mid_sample
        displacement = None
        lower = None
        if center is None:
            state = STATUS_FAIL if any(map(reliable_failure, ends)) else "BUDGET"
        else:
            observations = [*ends, center]
            if any(map(reliable_failure, observations)):
                state = STATUS_FAIL
            elif not all(map(_clear, observations)):
                state = STATUS_UNRESOLVED
            else:
                displacement = context.displacement
                assert displacement is not None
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
                    return split_interval()
        return stop_interval(
            {
                "depth": depth,
                "state": state,
                "displacement_mm": displacement,
                "lower_mm": lower,
            }
        )

    # Seed every knot and each segment midpoint before spending the adaptive budget.
    run = run_adaptive_intervals(
        [(Fraction(i), Fraction(i + 1)) for i in range(model.segments)],
        max_depth=model.max_depth,
        max_evaluations=model.max_poses,
        evaluate=evaluate,
        classify=classify,
        displacement_bound=bound,
        seeds=(Fraction(i, 2) for i in range(2 * model.segments + 1)),
        seed_respects_budget=False,
        guard_float_collisions=False,
    )
    leaves = sorted(run.leaves, key=lambda leaf: leaf.lo)
    intervals = [{"lo": float(leaf.lo), "hi": float(leaf.hi), **leaf.payload} for leaf in leaves]
    ordered = [run.samples[t] for t in sorted(run.samples)]
    critical = select_critical(ordered, use_nonoverlap_volume=True)
    assert critical is not None
    status = (
        STATUS_FAIL
        if reliable_failure(critical)
        else (STATUS_SCREENED if all(x["state"] == STATUS_SCREENED for x in intervals) else STATUS_UNRESOLVED)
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
        "intervals": intervals,
    }


SHORT = "BUDGET_SHORTFALL"


def _prepare(
    model: Assembly,
    *,
    tight_bounds: bool = False,
    profile_cache: dict[str, dict[str, Any]] | None = None,
) -> tuple[Any, dict[str, Any], dict[str, ImportMetadata], list[dict[str, Any]]]:
    """Load the fixed parts once so matched-pose evaluation stays cheap."""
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
                "reach_bound_method": meta[key].bound_method,
            }
        )
    if tight_bounds:
        profiles = _profiles(api, solids, meta, True, profile_cache)
        for entry in links:
            key = entry["id"]
            entry["reach_bound_method"] = _tight_method(meta[key], profiles.get(key))
    return api, solids, meta, links


def pair_at(model: Assembly, a: str, b: str, t: float) -> dict[str, Any]:
    """Measure one pair at an arbitrary waypoint index without re-running the sweep."""
    _verify(model)
    if (
        a == b
        or a not in {link.part.id for link in model.links}
        or b not in {link.part.id for link in model.links}
    ):
        raise ConfigError("pair_at requires two distinct existing part IDs", location=f"{a}/{b}")
    return _pair_at(model, a, b, t, _prepare(model))


def _pair_at(
    model: Assembly,
    a: str,
    b: str,
    t: float,
    prepared: tuple[Any, dict[str, Any], dict[str, ImportMetadata], list[dict[str, Any]]],
) -> dict[str, Any]:
    api, solids, meta, _links = prepared
    precision = _enforce_precision_policy(meta[a], meta[b], model.checks.numerical_allowance_mm)
    poses = model.transforms(t)
    raw = OcctBackend.query(
        api,
        lambda: _placed(api, solids[a], poses[a]),
        _placed(api, solids[b], poses[b]),
        t,
        f"q{round(t * 1000):06d}",
        poses[a],
        min(meta[a].volume_mm3, meta[b].volume_mm3),
    )
    measurement = classify_measurement(raw, model.checks)
    return {"t": t, **_record(measurement), "precision": precision}


def _stack(
    branch: list[Link],
    tip: Link,
    meta: ImportMetadata,
    points: tuple[Point3, ...] | None = None,
) -> list[dict[str, Any]]:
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
        if pivot is None:
            start = max(math.dist(origin, c) for c in corners)
            if points:
                start = min(start, max(math.dist(origin, p) for p in points))
            radius += start
        else:
            radius += math.dist(pivot, origin)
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
    model: Assembly,
    api: Any,
    solids: dict[str, Any],
    meta: dict[str, ImportMetadata],
    a: str,
    b: str,
    *,
    tight_bounds: bool = False,
    profile_cache: dict[str, dict[str, Any]] | None = None,
    thermal_terms: dict[str, dict[str, Any]] | None = None,
    mount_allowances: dict[str, float] | None = None,
) -> dict[str, Any]:
    links = {v.part.id: v for v in model.links}
    branches = _branches(links, a, b)
    reach: dict[str, tuple[Point3, ...] | None] = {}
    for branch in branches.values():
        for link in branch:
            key = link.part.id
            if key not in reach:
                reach[key] = reach_points(api, solids[key], meta[key], tight_bounds)
    terms = [
        term
        for k, branch in branches.items()
        for term in _stack(branch, links[k], meta[k], reach.get(links[k].part.id))
    ]
    if thermal_terms:
        for key in (a, b):
            term = thermal_terms.get(key)
            if term is not None:
                terms.append(dict(term))
    if mount_allowances:
        for branch in branches.values():
            for node in branch:
                if allowance := mount_allowances.get(node.part.id):
                    terms.append(dict(part=node.part.id, source="thermal_mount", mm=allowance))
    budget = math.fsum(x["mm"] for x in terms)
    advisory = math.sqrt(math.fsum(x["mm"] * x["mm"] for x in terms))
    target = model.checks.required_gap_mm + budget
    expanded = replace(model, checks=replace(model.checks, required_gap_mm=target))
    result = _pair(
        expanded,
        api,
        solids,
        meta,
        a,
        b,
        tight_bounds=tight_bounds,
        profile_cache=profile_cache,
    )
    result["expanded_status"] = result["status"]
    nominal = result["status"]
    failures = []
    base: dict[str, Any] | None = None
    if budget and nominal != STATUS_SCREENED:
        base = _pair(
            model,
            api,
            solids,
            meta,
            a,
            b,
            tight_bounds=tight_bounds,
            profile_cache=profile_cache,
        )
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
    advisory_target = model.checks.required_gap_mm + advisory
    evidence = base if base is not None else result
    advisory_lowers = [x["lower_mm"] for x in evidence["intervals"] if x["lower_mm"] is not None]
    advisory_margin = min(advisory_lowers) - advisory_target if advisory_lowers else None
    result.update(
        nominal_status=nominal,
        budget_mm=budget,
        terms=terms,
        target_mm=target,
        margin_mm=margin,
        advisory_rss_mm=advisory,
        advisory_rss_margin_mm=advisory_margin,
        advisory_target_mm=advisory_target,
        advisory_note="RSS is informational only; additive worst-case bounds gate screening.",
    )
    return result


def _verify(assembly: Assembly) -> None:
    for link in assembly.links:
        if hashlib.sha256(link.part.path.read_bytes()).hexdigest() != link.part.digest:
            raise InputError("STEP content changed after loading the assembly")


_WORKER_PROFILES: dict[str, dict[str, Any]] = {}


def _init_worker(model: Assembly, tight_bounds: bool = False) -> None:
    global _WORKER_STATE, _WORKER_PROFILES
    _WORKER_PROFILES = {}
    api, solids, meta, _links = _prepare(model, tight_bounds=tight_bounds, profile_cache=_WORKER_PROFILES)
    _WORKER_STATE = (model, api, solids, meta, tight_bounds)


def _worker_pair(task: tuple[str, str]) -> dict[str, Any]:
    if _WORKER_STATE is None:
        raise RuntimeError("Assembly worker state was not initialized")
    model, api, solids, meta, tight_bounds = _WORKER_STATE
    return _assess(
        model,
        api,
        solids,
        meta,
        *task,
        tight_bounds=tight_bounds,
        profile_cache=_WORKER_PROFILES,
    )


def analyze_assembly(
    model: Assembly,
    *,
    out: Path | None = None,
    surface: tuple[str, str] | None = None,
    level: int = 3,
    jobs: int = 1,
    timeout_s: float | None = None,
    tight_bounds: bool = False,
) -> dict[str, Any]:
    """Check every pair. An optional new folder receives the report and a representative STEP pose."""
    if out is not None:
        out = Path(out).absolute()
        if out.exists() or out.is_symlink():
            raise OutputError("Use a new assembly output directory")
    validate_jobs(jobs)
    validate_timeout(timeout_s)
    if surface is not None and (
        len(surface) != 2
        or len(set(surface)) != 2
        or not set(surface) <= {v.part.id for v in model.links}
        or type(level) is not int
        or not 0 <= level <= 5
    ):
        raise ConfigError("Supply two distinct assembly IDs and a surface level from 0 to 5")
    _verify(model)
    profile_cache: dict[str, dict[str, Any]] = {}
    api, solids, meta, links = _prepare(model, tight_bounds=tight_bounds, profile_cache=profile_cache)
    if not tight_bounds:
        for entry in links:
            entry["reach_bound_method"] = "aabb_corner"
    specs = list(combinations(solids, 2))
    if jobs > 1 or timeout_s is not None:
        pairs = parallel_map(
            _worker_pair,
            specs,
            jobs=jobs,
            initializer=_init_worker,
            initargs=(model, tight_bounds),
            timeout_s=timeout_s,
        )
    else:
        pairs = [
            _assess(
                model,
                api,
                solids,
                meta,
                a,
                b,
                tight_bounds=tight_bounds,
                profile_cache=profile_cache,
            )
            for a, b in specs
        ]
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
        "reach_bounds": {
            "tight": tight_bounds,
            "methods": {p["id"]: p["reach_bound_method"] for p in links},
        },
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
