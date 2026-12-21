"""Discrete home-position changes with full reimported assembly checks."""

from __future__ import annotations

import json
import math
import shutil
import tempfile
from collections.abc import Iterator
from itertools import combinations, product
from pathlib import Path
from typing import Any

from .assembly import _verify, analyze_assembly
from .config import parse_document
from .errors import ConfigError, InputError, OutputError
from .geometry.occt import _load_part, _occt, _write_step
from .mechanism import Assembly, load_assembly

Vector = tuple[float, float, float]


def _grid(parts: list[str], directions: list[Vector], steps: int, step_mm: float) -> list[dict[str, Vector]]:
    if (
        not parts
        or len(set(parts)) != len(parts)
        or not directions
        or type(steps) is not int
        or not 1 <= steps <= 128
        or isinstance(step_mm, bool)
        or not math.isfinite(step_mm)
        or not 1e-6 <= step_mm <= 1e6 / steps
    ):
        raise ConfigError("Supply unique leaves, rays, 1..128 steps and a positive supported step")
    rays = []
    for ray in directions:
        length = math.hypot(*ray)
        if len(ray) != 3 or not math.isfinite(length) or length < 1e-12:
            raise ConfigError("Each direction must be a finite nonzero 3-vector")
        rays.append(tuple(x / length for x in ray))
    grid: list[dict[str, Vector]] = [{}]
    for cost in range(1, steps + 1):
        for count in range(1, min(len(parts), cost) + 1):
            for subset in combinations(parts, count):
                for cuts in combinations(range(1, cost), count - 1):
                    for axes in product(rays, repeat=count):
                        edges = (0, *cuts, cost)
                        moves: dict[str, Vector] = {}
                        for i, k in enumerate(subset):
                            d = (edges[i + 1] - edges[i]) * step_mm
                            x, y, z = axes[i]
                            moves[k] = (x * d, y * d, z * d)
                        grid.append(moves)
                        if len(grid) > 129:
                            raise ConfigError("Search exceeds 128 nonzero candidates")
    return grid


def _trial(model: Assembly, raw: dict[str, Any], folder: Path, moves: dict[str, Vector]) -> Assembly:
    api = _occt()
    folder.mkdir()
    expected = {}
    for node in model.links:
        k = node.part.id
        dest = folder / f"part-{k}.step"
        if k not in moves:
            shutil.copyfile(node.part.path, dest)
            continue
        solid, meta = _load_part(node.part, api)
        tr = api["gp_Trsf"]()
        tr.SetTranslation(api["gp_Vec"](*moves[k]))
        _write_step(dest, api["BRepBuilderAPI_Transform"](solid, tr, True).Shape())
        expected[k] = meta
    manifest = folder / "design.json"
    manifest.write_text(json.dumps(raw, allow_nan=False, separators=(",", ":")), encoding="utf8")
    candidate = load_assembly(manifest)
    for old, new in zip(model.links, candidate.links, strict=True):
        k = old.part.id
        if k not in moves:
            if old.part.digest != new.part.digest:
                raise InputError("Unchanged STEP bytes differ")
            continue
        _, actual = _load_part(new.part, api)
        before = expected[k]
        if not math.isclose(actual.volume_mm3, before.volume_mm3, abs_tol=1e-9, rel_tol=1e-7) or any(
            abs(x + moves[k][i % 3] - actual.aabb_mm[i]) > 1e-6 for i, x in enumerate(before.aabb_mm)
        ):
            raise InputError("STEP reimport changed the expected extents or volume")
    return candidate


def _continuous(
    part: str, ray: Vector, limit: float, precision: float, history: list[dict[str, Any]]
) -> Iterator[dict[str, Vector]]:
    """Scout the whole line before refining the first observed feasible transition."""
    unit = _grid([part], [ray], 1, 1.0)[1][part]

    def move(d: float) -> dict[str, Vector]:
        return {part: (unit[0] * d, unit[1] * d, unit[2] * d)}

    yield {}
    if history[-1]["margin_mm"] is not None:
        return
    first = None
    for i in range(1, 9):
        yield move(limit * i / 8)
        if history[-1]["margin_mm"] is not None and first is None:
            first = i
    if first is None:
        return
    lo, hi = limit * (first - 1) / 8, limit * first / 8
    while hi - lo > precision:
        mid = (lo + hi) / 2
        yield move(mid)
        if history[-1]["margin_mm"] is not None:
            hi = mid
        else:
            lo = mid


def refine(
    config: str | Path, *, part: str, direction: Vector, max_mm: float, precision_mm: float, out: Path
) -> dict[str, Any]:
    """Find a locally screened transition along one authorized home translation."""
    if (
        isinstance(max_mm, bool)
        or isinstance(precision_mm, bool)
        or not 1e-6 <= precision_mm <= max_mm <= 1e6
    ):
        raise ConfigError("Require 0.000001 <= precision_mm <= max_mm <= 1000000")
    return _search(
        config, parts=[part], directions=[direction], steps=1, step_mm=max_mm, out=out, precision=precision_mm
    )


def resolve(
    config: str | Path, *, parts: list[str], directions: list[Vector], step_mm: float, steps: int, out: Path
) -> dict[str, Any]:
    """Minimize total shift over screened combinations on the declared finite grid."""
    return _search(
        config, parts=parts, directions=directions, step_mm=step_mm, steps=steps, out=out, precision=None
    )


def _search(
    config: str | Path,
    *,
    parts: list[str],
    directions: list[Vector],
    step_mm: float,
    steps: int,
    out: Path,
    precision: float | None,
) -> dict[str, Any]:
    """Minimize total shift over screened combinations on the declared finite grid."""
    out = Path(out).absolute()
    if out.exists() or out.is_symlink():
        raise OutputError("Use a new resolution output directory")
    source = Path(config).resolve()
    model = load_assembly(source)
    text = source.read_text(encoding="utf8")
    if load_assembly(source) != model:
        raise InputError("Assembly changed during setup")
    leaves = {v.part.id for v in model.links} - {v.parent for v in model.links}
    if not set(parts) <= leaves:
        raise ConfigError("Only declared leaf parts may be relocated")
    grid = _grid(parts, directions, steps, step_mm)
    raw = parse_document(text)
    for item in raw["parts"]:
        item["file"] = f"part-{item['id']}.step"
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        folder = Path(tmp) / "resolution"
        folder.mkdir()
        baseline = analyze_assembly(model, out=folder / "before")
        history: list[dict[str, Any]] = []
        selected = None
        best = -math.inf
        cost_limit = math.inf
        candidates = (
            iter(grid)
            if precision is None
            else _continuous(parts[0], directions[0], step_mm, precision, history)
        )
        for moves in candidates:
            cost = math.fsum(math.hypot(*v) for v in moves.values())
            if precision is None and cost > cost_limit + 1e-9:
                break
            with tempfile.TemporaryDirectory(dir=tmp) as stage:
                trial = Path(stage) / "candidate"
                candidate = _trial(model, raw, trial, moves)
                result = analyze_assembly(candidate)
                failures = [
                    dict(pair=[p["a"], p["b"]], status=p["status"])
                    for p in result["pairs"]
                    if p["status"] != "SCREENED_UNDER_ASSUMPTIONS"
                ]
                margin = None if failures else min(p["margin_mm"] for p in result["pairs"])
                row = dict(
                    moves_mm=moves,
                    total_mm=cost,
                    status=result["status"],
                    counts=result["counts"],
                    blocking=failures,
                    margin_mm=margin,
                )
                history.append(row)
                if margin is not None and (margin > best if precision is None else cost < cost_limit):
                    best = margin
                    cost_limit = cost
                    selected = row
        if selected is not None:
            winner = _trial(model, raw, folder / "solution", selected["moves_mm"])
            final = analyze_assembly(winner, out=folder / "solution" / "evidence")
            if final["exit_code"] != 0:
                raise InputError("Selected design did not reproduce on final assembly check")
        _verify(model)
        if source.read_text(encoding="utf8") != text:
            raise InputError("Assembly changed during search")
        doc = dict(
            schema_version=2,
            command="resolve" if precision is None else "refine",
            status="SCREENED_UNDER_ASSUMPTIONS" if selected else "NO_SCREENED_DESIGN",
            exit_code=0 if selected else 3,
            baseline=baseline["status"],
            tool=baseline["tool"],
            kernel=baseline["kernel"],
            parts=parts,
            directions=directions,
            step_mm=step_mm,
            steps=steps,
            grid_size=len(grid),
            trials=history,
            selected=selected,
        )
        if precision is not None:
            for field in ("steps", "step_mm", "grid_size"):
                doc.pop(field)
            doc.update(
                max_mm=step_mm,
                precision_mm=precision,
                method="Eight scouting intervals, local bisection",
                bracket_mm=None
                if selected is None
                else [
                    max(
                        (
                            r["total_mm"]
                            for r in history
                            if r["total_mm"] < cost_limit and r["margin_mm"] is None
                        ),
                        default=0.0,
                    ),
                    cost_limit,
                ],
            )
        (folder / "search.json").write_text(json.dumps(doc, allow_nan=False, indent=2), encoding="utf8")
        if out.exists() or out.is_symlink():
            raise OutputError("Resolution destination appeared during search")
        folder.rename(out)
    return doc
