"""Deterministic geometry-independent sweep planners.

The only requirement on the measurement function is ``float -> Measurement``.
Sample keys are exact rationals so bisection midpoints can never collide with
endpoints or with each other at floating precision.
"""

from __future__ import annotations

import itertools
from collections import deque
from collections.abc import Callable
from fractions import Fraction
from typing import Protocol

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


def _is_failure(m: Measurement | None) -> bool:
    return bool(
        m
        and m.query_ok
        and m.trust_distance
        and (m.geometry_state == GEOMETRY_OVERLAP or m.threshold_state == "BELOW")
    )


def run_adaptive(config: Config, measure: MeasureFn, radius: float | None) -> Sweep:
    sampling = config.sampling
    g = config.checks.required_gap_mm
    e = config.checks.numerical_allowance_mm
    a, b = Fraction(config.motion.start), Fraction(config.motion.end)
    if b <= a:
        raise PlannerError("adaptive sweep requires a positive span")
    samples: dict[Fraction, Measurement] = {}

    def query(key: Fraction) -> Measurement | None:
        if key in samples:
            return samples[key]
        if len(samples) >= sampling.max_evaluations:
            return None
        result = measure(float(key))
        samples[key] = result
        return result

    query(a)
    query(b)
    queue: deque[tuple[Fraction, Fraction, int]] = deque([(a, b, 0)])
    leaves: list[Leaf] = []
    stop_reasons: list[str] = []
    diagnostics: list[dict[str, str]] = []

    def make_leaf(
        lo: Fraction,
        hi: Fraction,
        depth: int,
        classification: str,
        reason: str,
        *,
        mid: Measurement | None = None,
        displacement: float | None = None,
        lower: float | None = None,
        witnesses: tuple[str, ...] = (),
    ) -> None:
        leaves.append(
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
        stop_reasons.append(reason)

    while queue:
        lo, hi, depth = queue.popleft()
        mid_key = (lo + hi) / 2
        mid_collision = float(mid_key) == float(lo) or float(mid_key) == float(hi)
        mid = None if mid_collision else query(mid_key)
        endpoint_samples = (samples.get(lo), samples.get(hi))
        relevant = (*endpoint_samples, mid)
        failure_ids = tuple(m.pose_id for m in relevant if m is not None and _is_failure(m))
        unreliable = any(m is not None and (not m.query_ok or not m.trust_distance) for m in relevant)
        width = float(hi - lo)

        if mid is None:
            reason = (
                "midpoint rounds to an endpoint (numeric resolution exhausted)"
                if mid_collision
                else "evaluation budget exhausted before midpoint"
            )
            make_leaf(
                lo,
                hi,
                depth,
                LEAF_WITNESS if failure_ids else LEAF_UNRESOLVED,
                reason,
                witnesses=failure_ids,
            )
            continue

        bound = displacement_bound(config.motion, radius, width)
        if (
            bound is not None
            and mid.trust_distance
            and mid.gap_for_policy_mm is not None
            and any(
                x is not None
                and x.trust_distance
                and x.gap_for_policy_mm is not None
                and abs(x.gap_for_policy_mm - mid.gap_for_policy_mm) > bound + 2 * e
                for x in endpoint_samples
            )
        ):
            message = "Endpoint and midpoint gaps differ by more than the motion bound plus both allowances"
            diagnostics.append({"code": "BOUND_CONTRADICTION", "message": message, "location": mid.pose_id})
            make_leaf(
                lo,
                hi,
                depth,
                LEAF_WITNESS if failure_ids else LEAF_UNRESOLVED,
                message,
                mid=mid,
                displacement=bound,
                witnesses=failure_ids,
            )
            continue

        if mid.query_ok and mid.trust_distance and mid.geometry_state == GEOMETRY_OVERLAP:
            ids = tuple(dict.fromkeys((*failure_ids, mid.pose_id)))
            make_leaf(
                lo,
                hi,
                depth,
                LEAF_WITNESS,
                "reliable positive-volume overlap witness; remaining travel is uncharacterized",
                mid=mid,
                displacement=displacement_bound(config.motion, radius, width),
                witnesses=ids,
            )
            continue

        displacement = displacement_bound(config.motion, radius, width)
        lower: float | None = None
        if mid.trust_distance and displacement is not None and mid.gap_for_policy_mm is not None:
            lower = max(0.0, mid.gap_for_policy_mm - e - displacement)
        can_split = depth < sampling.max_depth and width > sampling.min_span and not mid_collision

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
            make_leaf(
                lo,
                hi,
                depth,
                LEAF_SCREENED,
                "lower estimate strictly exceeds required gap under stated assumptions",
                mid=mid,
                displacement=displacement,
                lower=lower,
            )
            continue
        if can_split:
            # increasing start coordinate as tie breaker
            queue.append((lo, mid_key, depth + 1))
            queue.append((mid_key, hi, depth + 1))
            continue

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
        make_leaf(
            lo,
            hi,
            depth,
            cls,
            reason,
            mid=mid,
            displacement=displacement,
            lower=lower,
            witnesses=failure_ids,
        )

    leaves.sort(key=lambda leaf: leaf.lo)
    # Exact partition check: no positive-width gaps or overlaps.
    cursor: Fraction = a
    for leaf in leaves:
        leaf_lo, leaf_hi = leaf.exact_lo, leaf.exact_hi
        if leaf_lo is None or leaf_hi is None or leaf_lo != cursor or leaf_hi <= leaf_lo:
            raise PlannerError("adaptive leaves do not form an exact partition of the requested range")
        cursor = leaf_hi
    if cursor != b:
        raise PlannerError("adaptive leaves do not cover the full requested range")

    return Sweep(
        samples={float(k): v for k, v in samples.items()},
        leaves=tuple(leaves),
        query_count=len(samples),
        plan={
            "mode": "adaptive",
            "max_depth": sampling.max_depth,
            "max_evaluations": sampling.max_evaluations,
            "min_span": sampling.min_span,
            "min_span_unit": sampling.min_span_unit,
            "evaluations": len(samples),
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
