"""Deterministic geometry-independent sweep planners.

The only requirement on the measurement function is ``float -> Measurement``.
Sample keys are exact rationals so bisection midpoints can never collide with
endpoints or with each other at floating precision.
"""

from __future__ import annotations

import itertools
from collections.abc import Callable
from fractions import Fraction
from typing import Protocol

from .adaptive import (
    IntervalContext,
    IntervalDecision,
    run_adaptive_intervals,
    split_interval,
    stop_interval,
)
from .errors import PlannerError
from .model import (
    GEOMETRY_OVERLAP,
    LEAF_SCREENED,
    LEAF_UNRESOLVED,
    LEAF_UNSCREENED_UNIFORM,
    LEAF_WITNESS,
    THRESHOLD_ABOVE,
    THRESHOLD_UNKNOWN,
    Bracket,
    Config,
    Leaf,
    Measurement,
    Sweep,
    reliable_failure,
)
from .motion import displacement_bound

MeasureFn = Callable[[float], Measurement]


class MeasurementProtocol(Protocol):
    def __call__(self, q: float) -> Measurement: ...


def _brackets(samples: dict[float, Measurement]) -> tuple[Bracket, ...]:
    out: list[Bracket] = []
    keys = sorted(samples)
    for a, b in itertools.pairwise(keys):
        ma, mb = samples[a], samples[b]
        if ma.threshold_state != mb.threshold_state:
            out.append(Bracket(a, b, ma.threshold_state, mb.threshold_state, ma.pose_id, mb.pose_id))
    return tuple(out)


def run_uniform(config: Config, measure: MeasureFn) -> Sweep:
    n = config.sampling.intervals
    if n is None or n < 1:
        raise PlannerError("uniform mode requires a positive interval count")
    a, b = Fraction(config.motion.start), Fraction(config.motion.end)
    samples: dict[Fraction, Measurement] = {}
    for i in range(n + 1):
        key = a + (b - a) * Fraction(i, n)
        if key not in samples:
            samples[key] = measure(float(key))
    radius = None  # uniform mode never claims interval screening
    leaves: list[Leaf] = []
    keys = sorted(samples)
    for lo, hi in itertools.pairwise(keys):
        leaves.append(
            Leaf(
                float(lo),
                float(hi),
                0,
                LEAF_UNSCREENED_UNIFORM,
                None,
                radius,
                None,
                config.checks.numerical_allowance_mm,
                None,
                (),
                "uniform mode samples endpoints only; between-pose coverage is unavailable",
                exact_lo=lo,
                exact_hi=hi,
            )
        )
    return Sweep(
        samples={float(k): v for k, v in samples.items()},
        leaves=tuple(leaves),
        query_count=len(samples),
        plan={
            "mode": "uniform",
            "intervals": n,
            "evaluations": len(samples),
            "budget": config.sampling.max_evaluations,
        },
    )


def run_adaptive(config: Config, measure: MeasureFn, radius: float | None) -> Sweep:
    sampling = config.sampling
    g = config.checks.required_gap_mm
    e = config.checks.numerical_allowance_mm
    a, b = Fraction(config.motion.start), Fraction(config.motion.end)
    if b <= a:
        raise PlannerError("adaptive sweep requires a positive span")
    stop_reasons: list[str] = []
    diagnostics: list[dict[str, str]] = []

    def evaluate(key: Fraction, ordinal: int) -> Measurement:
        return measure(float(key))

    def bound(lo: Fraction, hi: Fraction, mid_key: Fraction, width: float) -> float | None:
        return displacement_bound(config.motion, radius, width)

    def classify(context: IntervalContext[Measurement]) -> IntervalDecision[Leaf]:
        lo, hi, depth = context.lo, context.hi, context.depth
        mid = context.mid_sample
        width = context.width
        endpoint_samples = (context.lo_sample, context.hi_sample)
        relevant = (*endpoint_samples, mid)
        failure_ids = tuple(m.pose_id for m in relevant if m is not None and reliable_failure(m))
        unreliable = any(m is not None and (not m.query_ok or not m.trust_distance) for m in relevant)

        def leaf_decision(
            classification: str,
            reason: str,
            *,
            mid: Measurement | None = None,
            displacement: float | None = None,
            lower: float | None = None,
            witnesses: tuple[str, ...] = (),
        ) -> IntervalDecision[Leaf]:
            stop_reasons.append(reason)
            return stop_interval(
                Leaf(
                    float(lo),
                    float(hi),
                    depth,
                    classification,
                    mid.pose_id if mid else None,
                    radius if config.motion.kind == "revolute" else None,
                    displacement,
                    e,
                    lower,
                    witnesses,
                    reason,
                    exact_lo=lo,
                    exact_hi=hi,
                )
            )

        if mid is None:
            reason = (
                "midpoint rounds to an endpoint (numeric resolution exhausted)"
                if context.midpoint_collision
                else "evaluation budget exhausted before midpoint"
            )
            return leaf_decision(
                LEAF_WITNESS if failure_ids else LEAF_UNRESOLVED,
                reason,
                witnesses=failure_ids,
            )

        bound_mm = context.displacement
        if (
            bound_mm is not None
            and mid.trust_distance
            and mid.gap_for_policy_mm is not None
            and any(
                x is not None
                and x.trust_distance
                and x.gap_for_policy_mm is not None
                and abs(x.gap_for_policy_mm - mid.gap_for_policy_mm) > bound_mm + 2 * e
                for x in endpoint_samples
            )
        ):
            message = "Endpoint and midpoint gaps differ by more than the motion bound plus both allowances"
            diagnostics.append({"code": "BOUND_CONTRADICTION", "message": message, "location": mid.pose_id})
            return leaf_decision(
                LEAF_WITNESS if failure_ids else LEAF_UNRESOLVED,
                message,
                mid=mid,
                displacement=bound_mm,
                witnesses=failure_ids,
            )

        if mid.query_ok and mid.trust_distance and mid.geometry_state == GEOMETRY_OVERLAP:
            ids = tuple(dict.fromkeys((*failure_ids, mid.pose_id)))
            return leaf_decision(
                LEAF_WITNESS,
                "reliable positive-volume overlap witness; remaining travel is uncharacterized",
                mid=mid,
                displacement=bound_mm,
                witnesses=ids,
            )

        displacement = bound_mm
        lower: float | None = None
        if mid.trust_distance and displacement is not None and mid.gap_for_policy_mm is not None:
            lower = max(0.0, mid.gap_for_policy_mm - e - displacement)
        can_split = (
            depth < sampling.max_depth and width > sampling.min_span and not context.midpoint_collision
        )

        if (
            lower is not None
            and lower > g
            and all(
                x is not None
                and x.threshold_state == THRESHOLD_ABOVE
                and not x.volume_unresolved
                and x.error_code is None
                for x in relevant
            )
            and not failure_ids
            and not unreliable
        ):
            return leaf_decision(
                LEAF_SCREENED,
                "lower estimate strictly exceeds required gap under stated assumptions",
                mid=mid,
                displacement=displacement,
                lower=lower,
            )
        if can_split:
            return split_interval()

        if failure_ids:
            cls, reason = LEAF_WITNESS, "known failure present; no further subdivision permitted"
        elif not mid.trust_distance or mid.threshold_state == THRESHOLD_UNKNOWN:
            cls, reason = LEAF_UNRESOLVED, "unreliable or contradictory measurement at midpoint"
        elif displacement is None:
            cls, reason = (
                LEAF_UNRESOLVED,
                "enclosing radius unavailable; movement bound cannot be established",
            )
        elif depth >= sampling.max_depth:
            cls, reason = LEAF_UNRESOLVED, "maximum subdivision depth reached"
        elif width <= sampling.min_span:
            cls, reason = LEAF_UNRESOLVED, "minimum span reached"
        else:
            cls, reason = LEAF_UNRESOLVED, "evaluation budget exhausted or midpoint gap below threshold"
        return leaf_decision(
            cls,
            reason,
            mid=mid,
            displacement=displacement,
            lower=lower,
            witnesses=failure_ids,
        )

    run = run_adaptive_intervals(
        [(a, b)],
        max_depth=sampling.max_depth,
        max_evaluations=sampling.max_evaluations,
        evaluate=evaluate,
        classify=classify,
        displacement_bound=bound,
        seeds=(a, b),
        seed_respects_budget=True,
        guard_float_collisions=True,
    )
    leaves = sorted((entry.payload for entry in run.leaves), key=lambda leaf: leaf.lo)

    return Sweep(
        samples={float(k): v for k, v in run.samples.items()},
        leaves=tuple(leaves),
        query_count=len(run.samples),
        plan={
            "mode": "adaptive",
            "max_depth": sampling.max_depth,
            "max_evaluations": sampling.max_evaluations,
            "min_span": sampling.min_span,
            "min_span_unit": sampling.min_span_unit,
            "evaluations": len(run.samples),
            "radius_mm": radius,
            "diagnostics": diagnostics,
            "terminal_reasons": sorted(set(stop_reasons)),
        },
    )


def run_sweep(config: Config, measure: MeasureFn, radius: float | None) -> Sweep:
    if config.sampling.mode == "uniform":
        return run_uniform(config, measure)
    return run_adaptive(config, measure, radius)


def lead_brackets(sweep: Sweep) -> tuple[Bracket, ...]:
    return _brackets(sweep.samples)
