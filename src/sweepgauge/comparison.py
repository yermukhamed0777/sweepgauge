"""Paired design reviews using independent sweeps and matched, measured poses."""

from __future__ import annotations

import hashlib
import math
from typing import Any

from .analysis import STATUS_FAIL, STATUS_SCREENED, TOOL_VERSION, Result, _reliable_failure, analyze
from .errors import InputError
from .model import GEOMETRY_OVERLAP, THRESHOLD_ABOVE, Config, Measurement, classify_measurement


def _critical(result: Result) -> Measurement | None:
    # Prefer the largest measured overlap, then a threshold violation, then a tight approach.
    valid = [m for m in result.samples if m.query_ok and m.trust_distance and m.gap_for_policy_mm is not None]
    return min(
        valid,
        key=lambda m: (
            m.geometry_state != GEOMETRY_OVERLAP,
            not _reliable_failure(m),
            -(m.common_volume_mm3 or 0.0) if m.geometry_state == GEOMETRY_OVERLAP else 0.0,
            m.gap_for_policy_mm or 0.0,
            m.q,
        ),
        default=None,
    )


def _summary(r: Result) -> dict[str, Any]:
    bound = None
    interval = None
    if r.status == STATUS_SCREENED:
        limiting = min(
            (leaf.lower_estimate_mm, leaf.lo, leaf.hi)
            for leaf in r.leaves
            if leaf.lower_estimate_mm is not None
        )
        bound, lo, hi = limiting
        interval = [lo, hi]
    return {
        "status": r.status,
        "evaluations": r.counts["evaluations"],
        "min_sampled_gap_mm": r.extrema["min_sampled_reliable_gap_mm"],
        "lower_estimate_mm": bound,
        "limiting_interval": interval,
        "screened_margin_mm": None if bound is None else bound - r.config.checks.required_gap_mm,
        "moving_sha256": r.config.moving.digest,
        "fixed_sha256": r.config.fixed.digest,
    }


def _read_at(r: Result, q: float) -> tuple[Measurement, bool]:
    for m in r.samples:
        if m.q == q:
            return m, False
    from .geometry.occt import OcctBackend

    backend = OcctBackend()
    raw = backend.measure(backend.prepare(r.config), q, "replay")
    return classify_measurement(raw, r.config.checks), True


def _point(m: Measurement, extra: bool) -> dict[str, Any]:
    return {
        "geometry": m.geometry_state,
        "threshold": m.threshold_state,
        "gap_mm": m.gap_for_policy_mm if m.query_ok and m.trust_distance else None,
        "volume_mm3": m.common_volume_mm3,
        "extra_measurement": extra,
        "error": m.error_code,
        "volume_unresolved": m.volume_unresolved,
    }


def compare(baseline: Config, candidate: Config, *, reserve_mm: float = 0.0) -> dict[str, Any]:
    """Screen both configs and gate the candidate. Reserve is additional to the design gap."""
    if not math.isfinite(reserve_mm) or reserve_mm < 0:
        raise InputError("Reserve must be finite and nonnegative")
    if (
        baseline.motion != candidate.motion
        or baseline.checks != candidate.checks
        or baseline.sampling != candidate.sampling
    ):
        raise InputError("Comparison requires identical motion, clearance policy and sampling settings")
    before, after = analyze(baseline), analyze(candidate)
    old, new = _summary(before), _summary(after)
    selected: dict[float, list[str]] = {}
    for label, result in (("baseline", before), ("candidate", after)):
        chosen = _critical(result)
        if chosen is not None:
            selected.setdefault(chosen.q, []).append(label)
    rows = []
    replay_failed = False
    replay_unknown = False
    conflict = False
    for q, sources in sorted(selected.items()):
        a, extra_a = _read_at(before, q)
        b, extra_b = _read_at(after, q)
        left, right = _point(a, extra_a), _point(b, extra_b)
        delta = None
        if left["gap_mm"] is not None and right["gap_mm"] is not None:
            delta = right["gap_mm"] - left["gap_mm"]
        rows.append(
            {"q": q, "selected_by": sources, "baseline": left, "candidate": right, "gap_delta_mm": delta}
        )
        if extra_b and new["lower_estimate_mm"] is not None and right["gap_mm"] is not None:
            conflict |= right["gap_mm"] + candidate.checks.numerical_allowance_mm < new["lower_estimate_mm"]
        replay_failed |= _reliable_failure(b)
        replay_unknown |= (
            not b.query_ok
            or not b.trust_distance
            or b.error_code is not None
            or b.volume_unresolved
            or b.threshold_state != THRESHOLD_ABOVE
        )
    for config in (baseline, candidate):
        for part in (config.moving, config.fixed):
            if hashlib.sha256(part.path.read_bytes()).hexdigest() != part.digest:
                raise InputError("STEP file changed during comparison. Reload both designs.")
    if after.status == STATUS_FAIL or replay_failed:
        decision, code = "FAIL", 1
    elif replay_unknown or conflict or not rows:
        decision, code = "UNRESOLVED", 3
    elif after.status != STATUS_SCREENED:
        decision, code = after.status, 3
    elif new["screened_margin_mm"] <= reserve_mm:
        decision, code = "RESERVE_UNPROVEN", 3
    else:
        decision, code = STATUS_SCREENED, 0
    return {
        "schema_version": 1,
        "tool": {"name": "sweepgauge", "version": TOOL_VERSION},
        "command": "compare",
        "status": decision,
        "exit_code": code,
        "baseline": old,
        "candidate": new,
        "q_unit": baseline.motion.coordinate_unit,
        "motion": baseline.motion.normalized(),
        "checks": baseline.checks.normalized(),
        "sampling": baseline.sampling.normalized(),
        "reserve_mm": reserve_mm,
        "poses": rows,
        "candidate_bound_conflict": conflict,
        "changed_parts": [k for k in ("moving", "fixed") if old[k + "_sha256"] != new[k + "_sha256"]],
    }


def markdown(doc: dict[str, Any]) -> str:
    """Render only numeric evidence and controlled labels, never user-supplied paths."""

    def fmt(v: float | None) -> str:
        return "unknown" if v is None else f"{v:.9g}"

    lines = [
        f"## SweepGauge revision check - {doc['status']}",
        "",
        f"Required gap {fmt(doc['checks']['required_gap_mm'])} mm. "
        f"Extra reserve {fmt(doc['reserve_mm'])} mm.",
        "Changed STEP files (by hash) - " + (", ".join(doc["changed_parts"]) or "none"),
        "",
        "| Design | Sweep | Evaluations | Sampled min (mm) | Screened margin (mm) |",
        "|---|---|---:|---:|---:|",
    ]
    for key in ("baseline", "candidate"):
        s = doc[key]
        lines.append(
            f"| {key} | {s['status']} | {s['evaluations']} | {fmt(s['min_sampled_gap_mm'])} | "
            f"{fmt(s['screened_margin_mm'])} |"
        )
    if doc["candidate_bound_conflict"]:
        lines.extend(["", "Replay contradicts the candidate bound. Disregard the sweep margin."])
    unit = doc["q_unit"]
    if doc["candidate"]["limiting_interval"]:
        lo, hi = doc["candidate"]["limiting_interval"]
        lines.extend(["", f"Limiting candidate interval {lo} to {hi} {unit}."])
    lines.extend(["", f"| Pose ({unit}) | Baseline | Candidate | Gap change (mm) |", "|---:|---|---|---:|"])
    for row in doc["poses"]:

        def cell(point: dict[str, Any]) -> str:
            return f"{point['geometry']} / {point['threshold']} ({fmt(point['gap_mm'])} mm)"

        lines.append(
            f"| {row['q']} | {cell(row['baseline'])} | {cell(row['candidate'])} | "
            f"{fmt(row['gap_delta_mm'])} |"
        )
    lines.extend(
        ["", "Matched measurements are sampled poses. Screened margins depend on the model assumptions."]
    )
    return "\n".join(lines)
