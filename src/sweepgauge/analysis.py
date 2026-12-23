"""Public analysis API. Returns data; never prints or terminates the process."""

from __future__ import annotations

import itertools
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from ._version import __version__
from .errors import Diagnostic, PlannerError
from .model import (
    LEAF_SCREENED,
    LEAF_UNRESOLVED,
    LEAF_UNSCREENED_UNIFORM,
    LEAF_WITNESS,
    THRESHOLD_ABOVE,
    THRESHOLD_BELOW,
    Bracket,
    Config,
    Leaf,
    Measurement,
    RawMeasurement,
    classify_measurement,
    positive_overlap,
    reliable_failure,
    sanitize,
)
from .sampling import run_sweep

TOOL_VERSION = __version__

STATUS_FAIL = "FAIL"
STATUS_ERROR = "ERROR"
STATUS_UNRESOLVED = "UNRESOLVED"
STATUS_SAMPLED_ONLY = "SAMPLED_ONLY"
STATUS_SCREENED = "SCREENED_UNDER_ASSUMPTIONS"

EXIT_BY_STATUS = {
    STATUS_ERROR: 2,
    STATUS_FAIL: 1,
    STATUS_UNRESOLVED: 3,
    STATUS_SAMPLED_ONLY: 3,
    STATUS_SCREENED: 0,
}


@dataclass(frozen=True)
class Result:
    status: str
    exit_code: int
    config: Config
    backend: dict[str, Any]
    inputs: dict[str, Any]
    samples: tuple[Measurement, ...]
    leaves: tuple[Leaf, ...]
    brackets: tuple[Bracket, ...]
    counts: dict[str, Any]
    extrema: dict[str, Any]
    diagnostics: tuple[Diagnostic, ...]
    uncertainties: tuple[str, ...]
    plan: dict[str, Any]

    def normalized(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "tool": {"name": "sweepgauge", "version": TOOL_VERSION},
            "kernel": self.backend,
            "name": self.config.name,
            "config": self.config.normalized(),
            "inputs": self.inputs,
            "model_assumptions": self._assumptions(),
            "policy": {
                self.config.checks.clearance_key: self.config.checks.required_gap_mm,
                "numerical_allowance_mm": self.config.checks.numerical_allowance_mm,
                "contact_band_mm": self.config.checks.contact_band_mm,
                "volume_tolerance_mm3": self.config.checks.volume_tolerance_mm3,
                "allowance_is_user_assumption_not_certified_kernel_error": True,
            },
            "motion_frame": self.config.motion.normalized(),
            "result": {
                "status": self.status,
                "exit_code": self.exit_code,
                "counts": self.counts,
                "extrema": self.extrema,
                "references": {
                    "first_threshold_violation_pose_id": self.extrema.get("first_violation_pose_id"),
                    "first_positive_volume_pose_id": self.extrema.get("first_overlap_pose_id"),
                    "failure_pose_ids": self.counts.get("failure_pose_ids", []),
                },
            },
            "samples": [
                {**m.normalized(), "q_unit": self.config.motion.coordinate_unit} for m in self.samples
            ],
            "interval_leaves": [leaf.normalized() for leaf in self.leaves],
            "transition_brackets": [b.normalized() for b in self.brackets],
            "uncertainty": {
                "notes": list(self.uncertainties),
                "unresolved_leaf_bounds": [
                    [leaf.lo, leaf.hi] for leaf in self.leaves if leaf.classification == LEAF_UNRESOLVED
                ],
                "witness_leaf_bounds": [
                    [leaf.lo, leaf.hi] for leaf in self.leaves if leaf.classification == LEAF_WITNESS
                ],
                "uniform_unscreened_leaf_bounds": [
                    [leaf.lo, leaf.hi]
                    for leaf in self.leaves
                    if leaf.classification == LEAF_UNSCREENED_UNIFORM
                ],
                "first_failure_is_not_physical_onset": True,
            },
            "diagnostics": [d.to_dict() for d in self.diagnostics],
        }

    def _assumptions(self) -> dict[str, Any]:
        motion = self.config.motion
        a: dict[str, Any] = {
            "units": self.config.units,
            "world_frame_is_step_q0_frame": True,
            "axis_is_fixed_and_unit": True,
            "rigid_bodies": True,
            "numerical_allowance_mm": self.config.checks.numerical_allowance_mm,
        }
        if motion.kind == "revolute":
            a["enclosing_radius_mm"] = self.backend.get("enclosing_radius_mm")
            method = self.backend.get("reach_bound_method")
            if method == "conservative_hull":
                a["radius_source"] = (
                    "tolerance-padded convex hull of exact linear/planar B-Rep vertices at q=0, "
                    "cross-product bound"
                )
            elif method == "curved_certified":
                a["radius_source"] = (
                    "tolerance-padded certified curved B-Rep mesh and analytic surface reach bound "
                    "at q=0, cross-product bound"
                )
                if self.backend.get("reach_bound_fallback"):
                    a["radius_fallback"] = self.backend["reach_bound_fallback"]
            elif method == "aabb_fallback":
                a["radius_source"] = (
                    "tolerance-expanded AABB corners at q=0, cross-product bound "
                    "(curved certification fell back to aabb_fallback)"
                )
                if self.backend.get("reach_bound_fallback"):
                    a["radius_fallback"] = self.backend["reach_bound_fallback"]
            else:
                a["radius_source"] = "tolerance-expanded AABB corners at q=0, cross-product bound"
        precision = self.backend.get("precision")
        if precision:
            a["precision_compatibility_policy"] = {
                "per_part_floor_mm": precision["per_part_floor_mm"],
                "minimum_admissible_allowance_mm": precision["minimum_admissible_allowance_mm"],
                "note": (
                    "Compatibility policy only: topologically measured and STEP-declared tolerances "
                    "are not a certified error bound for every kernel operation."
                ),
            }
        return a

    def to_json_ready(self) -> dict[str, Any]:
        return cast(dict[str, Any], sanitize(self.normalized()))


def _input_dict(prepared: Any) -> dict[str, Any]:
    return {
        "moving": sanitize(prepared.moving),
        "fixed": sanitize(prepared.fixed),
        "unit_declaration_verified": True,
        "same_kernel_round_trip_is_internal_consistency_only": True,
    }


def analyze(config: Config, backend: Any | None = None, *, tight_bounds: bool = False) -> Result:
    """Run the configured check. Inject ``backend`` to substitute a test double."""
    if backend is None:
        from .geometry.occt import OcctBackend, backend_version

        backend = OcctBackend(tight_bounds=tight_bounds)

        kernel = {
            "distribution": "cadquery-ocp-novtk",
            "version": backend_version(),
            "available": True,
            "name": "OCCT B-rep",
        }
    else:
        kernel = {
            "distribution": getattr(backend, "name", "injected"),
            "version": getattr(backend, "version", "test"),
            "available": True,
            "name": "injected",
        }
    prepared = backend.prepare(config)
    native = getattr(prepared, "native", None)
    if isinstance(native, dict) and "precision" in native:
        kernel["precision"] = native["precision"]
    counter = itertools.count(1)

    def measure(q: float) -> Measurement:
        raw: RawMeasurement = backend.measure(prepared, q, f"p{next(counter):04d}")
        return classify_measurement(raw, config.checks)

    radius = prepared.radius_mm
    kernel["enclosing_radius_mm"] = radius
    kernel["reach_bound_method"] = (
        native.get("reach_bound_method", "aabb_corner") if isinstance(native, dict) else "aabb_corner"
    )
    if tight_bounds:
        detail = native.get("reach_bound_detail") if isinstance(native, dict) else None
        kernel["reach_bound_fallback"] = detail.get("fallback") if isinstance(detail, dict) else None
        if isinstance(detail, dict):
            kernel["reach_bound_faces"] = detail.get("faces")
            kernel["reach_bound_max_face_margin_mm"] = detail.get("max_face_margin_mm")
    sweep = run_sweep(config, measure, radius)
    samples = tuple(sweep.samples[q] for q in sorted(sweep.samples))
    leaves = tuple(sorted(sweep.leaves, key=lambda leaf: leaf.lo))

    failures = [m for m in samples if reliable_failure(m)]
    overlaps = [m for m in samples if positive_overlap(m, config.checks)]
    trusted = [m for m in samples if m.trust_distance and m.gap_for_policy_mm is not None]
    min_gap: float | None = None
    min_sample: Measurement | None = None
    for candidate in trusted:
        value = candidate.gap_for_policy_mm
        assert value is not None
        if min_gap is None or value < min_gap:
            min_gap = value
            min_sample = candidate

    diagnostics: list[Diagnostic] = []
    for m in samples:
        if m.error_code:
            diagnostics.append(Diagnostic(m.error_code, m.reason or "measurement error", location=m.pose_id))
    for item in sweep.plan.get("diagnostics", []):
        diagnostics.append(Diagnostic(str(item["code"]), str(item["message"]), location=item.get("location")))

    ordered_q = sorted(sweep.samples)
    brackets: tuple[Bracket, ...] = tuple(
        Bracket(
            a,
            b,
            sweep.samples[a].threshold_state,
            sweep.samples[b].threshold_state,
            sweep.samples[a].pose_id,
            sweep.samples[b].pose_id,
        )
        for a, b in itertools.pairwise(ordered_q)
        if sweep.samples[a].threshold_state != sweep.samples[b].threshold_state
    )

    if failures:
        status, exit_code = STATUS_FAIL, EXIT_BY_STATUS[STATUS_FAIL]
    elif config.sampling.mode == "adaptive":
        complete = bool(leaves) and all(leaf.classification == LEAF_SCREENED for leaf in leaves)
        clean = all(
            m.query_ok and m.trust_distance and m.error_code is None and not m.volume_unresolved
            for m in samples
        )
        all_above = bool(samples) and all(m.threshold_state == THRESHOLD_ABOVE for m in samples)
        needs_radius = config.motion.kind == "revolute" and radius is not None
        if complete and clean and all_above and (config.motion.kind == "prismatic" or needs_radius):
            status, exit_code = STATUS_SCREENED, EXIT_BY_STATUS[STATUS_SCREENED]
        else:
            status, exit_code = STATUS_UNRESOLVED, EXIT_BY_STATUS[STATUS_UNRESOLVED]
    else:
        clean = all(
            m.query_ok and m.trust_distance and m.error_code is None and not m.volume_unresolved
            for m in samples
        )
        above = bool(samples) and all(m.threshold_state == THRESHOLD_ABOVE for m in samples)
        expected_uniform_samples = (config.sampling.intervals or 0) + 1
        if clean and above and len(samples) == expected_uniform_samples:
            status, exit_code = STATUS_SAMPLED_ONLY, EXIT_BY_STATUS[STATUS_SAMPLED_ONLY]
        else:
            status, exit_code = STATUS_UNRESOLVED, EXIT_BY_STATUS[STATUS_UNRESOLVED]

    unresolved = [leaf for leaf in leaves if leaf.classification == LEAF_UNRESOLVED]
    witnesses = [leaf for leaf in leaves if leaf.classification == LEAF_WITNESS]
    uniform_leaves_list = [leaf for leaf in leaves if leaf.classification == LEAF_UNSCREENED_UNIFORM]
    uncertainties: list[str] = []
    if unresolved:
        uncertainties.append(f"{len(unresolved)} interval leaf(ves) remain unresolved")
    if witnesses:
        uncertainties.append(
            f"{len(witnesses)} witness leaf(ves) contain a demonstrated failure; the remainder "
            "of each such interval is uncharacterized"
        )
    if uniform_leaves_list:
        uncertainties.append(f"{len(uniform_leaves_list)} uniform leaves are unscreened between samples")
    if any(m.geometry_state == "CONTACT_OR_UNRESOLVED_OVERLAP" for m in samples):
        uncertainties.append("near-zero distance cannot exclude a tiny positive-volume intersection")
    if config.motion.kind == "revolute" and radius is None:
        uncertainties.append("enclosing radius unavailable; rotation movement bound cannot be established")
    uncertainties.append("numerical allowance is an operator assumption, not a certified OCCT error bound")

    counts: dict[str, Any] = {
        "evaluations": sweep.query_count,
        "samples": len(samples),
        "leaves": len(leaves),
        "screened_leaves": sum(1 for leaf in leaves if leaf.classification == LEAF_SCREENED),
        "witness_leaves": sum(1 for leaf in leaves if leaf.classification == LEAF_WITNESS),
        "unresolved_leaves": sum(1 for leaf in leaves if leaf.classification == LEAF_UNRESOLVED),
        "uniform_leaves": sum(1 for leaf in leaves if leaf.classification == LEAF_UNSCREENED_UNIFORM),
        "below_samples": sum(1 for m in samples if m.threshold_state == THRESHOLD_BELOW),
        "overlap_samples": len(overlaps),
        "transition_brackets": len(brackets),
        "failure_pose_ids": [m.pose_id for m in failures],
    }
    extrema: dict[str, Any] = {
        "min_sampled_reliable_gap_mm": min_gap,
        "min_gap_pose_id": min_sample.pose_id if min_sample else None,
        "min_gap_q": min_sample.q if min_sample else None,
        "first_violation_q": failures[0].q if failures else None,
        "first_violation_pose_id": failures[0].pose_id if failures else None,
        "first_overlap_q": overlaps[0].q if overlaps else None,
        "first_overlap_pose_id": overlaps[0].pose_id if overlaps else None,
        "first_violation_and_first_overlap_differ": bool(
            failures and overlaps and failures[0].pose_id != overlaps[0].pose_id
        ),
    }
    if len(samples) != sweep.query_count:
        raise AssertionError("sample count differs from distinct evaluation count")
    classified_total = (
        counts["screened_leaves"]
        + counts["witness_leaves"]
        + counts["unresolved_leaves"]
        + counts["uniform_leaves"]
    )
    if classified_total != counts["leaves"]:
        raise PlannerError("interval leaf classification counts do not partition the leaf list")
    return Result(
        status=status,
        exit_code=exit_code,
        config=config,
        backend=kernel,
        inputs=_input_dict(prepared),
        samples=samples,
        leaves=leaves,
        brackets=brackets,
        counts=counts,
        extrema=extrema,
        diagnostics=tuple(diagnostics),
        uncertainties=tuple(uncertainties),
        plan=sweep.plan,
    )


def write_report(result: Result, directory: str | os.PathLike[str]) -> None:
    """Write result.json, poses.csv, intervals.csv and report.html into a new directory."""
    from .reporting.csv_report import write_csvs
    from .reporting.html_report import write_html
    from .reporting.json_report import write_json

    out = Path(directory)
    out.mkdir(parents=True, exist_ok=False)
    try:
        write_json(result, out / "result.json")
        write_csvs(result, out)
        write_html(result, out / "report.html")
    except Exception:
        for child in sorted(out.iterdir(), reverse=True):
            if child.is_file():
                child.unlink()
        out.rmdir()
        raise
