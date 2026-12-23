"""Bounded material and assembly deviations, with discrete fixed-part relocation."""

from __future__ import annotations

import hashlib
import json
import math
import shutil
import tempfile
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

from .analysis import STATUS_FAIL, STATUS_SCREENED, TOOL_VERSION, Result, analyze, write_report
from .config import load_config, parse_document
from .errors import InputError, OutputError
from .geometry.occt import OcctBackend, export_fixed_shift
from .model import Config
from .motion import normalize_axis

Vector = tuple[float, float, float]
MAX_TRIALS = 128


def _valid(x: float) -> bool:
    return type(x) in (int, float) and math.isfinite(x)


@dataclass(frozen=True)
class Tolerances:
    """Upper bounds on point displacement in mm and joint indexing error in degrees."""

    moving_mm: float
    fixed_mm: float
    placement_mm: float
    index_deg: float = 0.0

    def __post_init__(self) -> None:
        if any(not _valid(v) or v < 0 for v in asdict(self).values()) or self.index_deg > 180:
            raise InputError("Use nonnegative finite bounds and an indexing error of at most 180 degrees")

    def budget(self, radius_mm: float | None) -> dict[str, float]:
        if self.index_deg and (radius_mm is None or not _valid(radius_mm) or radius_mm <= 0):
            raise InputError("Indexing error requires a revolute joint with a known positive radius")
        terms = {
            "moving": self.moving_mm,
            "fixed": self.fixed_mm,
            "placement": self.placement_mm,
            "index": 2 * (radius_mm or 0.0) * math.sin(math.radians(self.index_deg) / 2),
        }
        try:
            total = math.fsum(terms.values())
        except OverflowError as exc:
            raise InputError("Tolerance stack is too large") from exc
        if not math.isfinite(total):
            raise InputError("Tolerance stack is too large")
        # Advisory only: independent random errors combine in quadrature. This
        # value never replaces the conservative additive `total` for screening.
        advisory = math.sqrt(math.fsum(value * value for value in terms.values()))
        return {**terms, "total": total, "advisory_rss_mm": advisory}


def _verify(config: Config) -> None:
    for part in (config.moving, config.fixed):
        if hashlib.sha256(part.path.read_bytes()).hexdigest() != part.digest:
            raise InputError("STEP input changed since configuration load")


def _raised(config: Config, budget: float) -> Config:
    gap = config.checks.required_gap_mm
    target = gap + budget
    if not math.isfinite(target) or (budget > 0 and target <= gap):
        raise InputError("Tolerance stack exceeds the supported numeric range")
    return replace(config, checks=replace(config.checks, required_gap_mm=target))


def _summary(result: Result) -> dict[str, Any]:
    return {
        "status": result.status,
        "evaluations": result.counts["evaluations"],
        "min_sampled_gap_mm": result.extrema["min_sampled_reliable_gap_mm"],
        "min_gap_q": result.extrema["min_gap_q"],
        "first_violation_q": result.extrema["first_violation_q"],
        "unresolved_leaves": result.counts["unresolved_leaves"],
    }


def tolerance(config: Config, bounds: Tolerances, *, tight_bounds: bool = False) -> dict[str, Any]:
    """Screen additive geometric losses independently of numerical allowance."""
    if bounds.index_deg and config.motion.kind != "revolute":
        raise InputError("Indexing error applies only to a revolute joint")
    _verify(config)
    nominal = analyze(config, tight_bounds=tight_bounds)
    radius = nominal.backend.get("enclosing_radius_mm")
    contributions = bounds.budget(radius)
    raised = _raised(config, contributions["total"])
    screened = analyze(raised, tight_bounds=tight_bounds) if contributions["total"] else nominal
    advisory_rss = contributions["advisory_rss_mm"]
    advisory_margin = None
    if nominal.status == STATUS_SCREENED:
        lowers = [leaf.lower_estimate_mm for leaf in nominal.leaves if leaf.lower_estimate_mm is not None]
        if lowers:
            advisory_margin = min(lowers) - (config.checks.required_gap_mm + advisory_rss)
    _verify(config)
    margin = None
    low = None
    interval = None
    if nominal.status == STATUS_FAIL:
        status, code = "FAIL", 1
    elif nominal.status != STATUS_SCREENED:
        status, code = nominal.status, 3
    elif screened.status == STATUS_FAIL:
        status, code = "BUDGET_SHORTFALL", 3
    elif screened.status != STATUS_SCREENED:
        status, code = screened.status, 3
    else:
        low, lo, hi = min(
            (leaf.lower_estimate_mm, leaf.lo, leaf.hi)
            for leaf in screened.leaves
            if leaf.lower_estimate_mm is not None
        )
        margin = low - raised.checks.required_gap_mm
        interval = [lo, hi]
        status, code = STATUS_SCREENED, 0
    doc = {
        "schema_version": 1,
        "tool": {"name": "sweepgauge", "version": TOOL_VERSION},
        "command": "tolerance",
        "status": status,
        "exit_code": code,
        "bounds": asdict(bounds),
        "contributions_mm": contributions,
        "advisory_rss_mm": advisory_rss,
        "advisory_rss_margin_mm": advisory_margin,
        "advisory_note": "RSS is informational only; additive worst-case bounds gate screening.",
        "radius_mm": radius,
        "original_gap_mm": config.checks.required_gap_mm,
        "screening_target_mm": raised.checks.required_gap_mm,
        "numerical_allowance_mm": config.checks.numerical_allowance_mm,
        "motion": config.motion.normalized(),
        "sampling": config.sampling.normalized(),
        "q_unit": config.motion.coordinate_unit,
        "limiting_interval": interval,
        "nominal": _summary(nominal),
        "expanded_target": _summary(screened),
        "remaining_margin_mm": margin,
        "lower_estimate_mm": low,
        "checks": config.checks.normalized(),
        "kernel_version": nominal.backend["version"],
        "moving_sha256": config.moving.digest,
        "fixed_sha256": config.fixed.digest,
    }
    return doc


def _directions(vectors: list[Vector]) -> list[Vector]:
    out: list[Vector] = []
    for v in vectors:
        if len(v) != 3 or not all(_valid(x) for x in v):
            raise InputError("Each direction needs three finite components")
        norm = math.hypot(*v)
        if not math.isfinite(norm) or norm < 1e-12:
            raise InputError("Use a nonzero direction of representable length")
        axis = (v[0] / norm, v[1] / norm, v[2] / norm)
        if axis not in out:
            out.append(axis)
    if not out:
        raise InputError("Provide at least one permitted direction")
    return out


def _save(path: Path, doc: dict[str, Any]) -> None:
    path.write_text(json.dumps(doc, indent=2, allow_nan=False) + "\n", encoding="utf8")


def _design(config: Config, folder: Path) -> dict[str, Any]:
    doc = config.normalized()
    # Preserve the original axis if normalizing a second time would change a component by an ulp.
    if normalize_axis(config.motion.axis) != config.motion.axis:
        doc["motion"]["axis"] = parse_document(config.config_file.read_text(encoding="utf8"))["motion"][
            "axis"
        ]
    doc["moving"] = {"id": config.moving.id, "file": "moving.step"}
    doc["fixed"] = {"id": config.fixed.id, "file": "fixed.step"}
    _save(folder / "design.json", doc)
    return doc


def optimize(
    config: Config, bounds: Tolerances, *, directions: list[Vector], step_mm: float, steps: int, out: Path
) -> dict[str, Any]:
    """Find the first screened distance on user-authorized rays. Preserve source files."""
    if config.sampling.mode != "adaptive":
        raise InputError("Optimization requires adaptive sampling")
    axes = _directions(directions)
    if type(steps) is not int or steps < 1 or steps * len(axes) > MAX_TRIALS:
        raise InputError(f"Choose 1 to {MAX_TRIALS} nonzero trials across all directions")
    if not _valid(step_mm) or step_mm <= 0 or not math.isfinite(step_mm * steps):
        raise InputError("Step length must be positive and finite")
    if step_mm <= config.checks.numerical_allowance_mm:
        raise InputError("Use a step larger than the configured numerical allowance")
    out = Path(out).absolute()
    if out.exists() or out.is_symlink():
        raise OutputError("Choose a new optimization directory", location=out.name)
    _verify(config)
    prepared = OcctBackend().prepare(config)
    bounds.budget(prepared.radius_mm)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        base = Path(tmp)
        work = base / "trial"
        work.mkdir()
        shutil.copyfile(config.moving.path, work / "moving.step")
        design = _design(config, work)
        attempts = []
        chosen = None
        best = None
        for i in range(steps + 1):
            for axis in axes if i else [(0.0, 0.0, 0.0)]:
                shift = (axis[0] * (step_mm * i), axis[1] * (step_mm * i), axis[2] * (step_mm * i))
                fixed = work / "fixed.step"
                if i:
                    export_fixed_shift(prepared, shift, fixed)
                else:
                    shutil.copyfile(config.fixed.path, fixed)
                candidate = load_config(work / "design.json")
                if candidate.motion != config.motion or candidate.moving.digest != config.moving.digest:
                    raise InputError("Candidate changed the moving part or motion")
                if i:
                    actual = OcctBackend().prepare(candidate).fixed
                    expected = [x + shift[j % 3] for j, x in enumerate(prepared.fixed.aabb_mm)]
                    if any(
                        abs(x - y) > config.checks.numerical_allowance_mm
                        for x, y in zip(actual.aabb_mm, expected, strict=True)
                    ) or not math.isclose(
                        actual.volume_mm3, prepared.fixed.volume_mm3, rel_tol=1e-7, abs_tol=1e-10
                    ):
                        raise InputError("Reimported STEP placement or volume did not reproduce")
                study = tolerance(candidate, bounds)
                if not i:
                    source = study.copy()
                margin = study["remaining_margin_mm"]
                trial = {
                    "shift_mm": list(shift),
                    "distance_mm": i * step_mm,
                    "status": study["status"],
                    "remaining_margin_mm": margin,
                    "fixed_sha256": candidate.fixed.digest,
                    "nominal": study["nominal"],
                    "expanded_target": study["expanded_target"],
                }
                attempts.append(trial)
                if margin is not None and (best is None or margin > best):
                    best = margin
                    chosen = study
                    chosen["shift_mm"] = list(shift)
                    chosen["distance_mm"] = i * step_mm
                    shutil.copyfile(fixed, base / "winner.step")
            if chosen is not None:
                break
        _verify(config)
        report = {
            "schema_version": 1,
            "command": "optimize",
            "tool": study["tool"],
            "status": "SCREENED_CANDIDATE" if chosen else "NO_SCREENED_CANDIDATE",
            "exit_code": 0 if chosen else 3,
            "bounds": asdict(bounds),
            "directions": [list(v) for v in axes],
            "step_mm": step_mm,
            "steps": steps,
            "trials": attempts,
            "selected": chosen,
            "original": source,
        }
        bundle = base / "bundle"
        bundle.mkdir()
        if chosen:
            shutil.copyfile(base / "winner.step", bundle / "fixed.step")
            shutil.copyfile(work / "moving.step", bundle / "moving.step")
            _save(bundle / "design.json", design)
            final = load_config(bundle / "design.json")
            if final.fixed.digest != chosen["fixed_sha256"] or final.moving.digest != config.moving.digest:
                raise InputError("Output digest mismatch")
            design["checks"]["required_gap_mm"] = chosen["screening_target_mm"]
            _save(bundle / "check.json", design)
            repeat = analyze(load_config(bundle / "check.json"))
            if repeat.status != STATUS_SCREENED:
                raise InputError("Selected candidate failed final independent reimport")
            write_report(repeat, bundle / "evidence")
        from .reporting.search import render_search

        (bundle / "search.html").write_text(render_search(report), encoding="utf8")
        _save(bundle / "search.json", report)
        if out.exists() or out.is_symlink():
            raise OutputError("Output path appeared during search")
        bundle.rename(out)
    return report
