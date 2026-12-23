"""Exact-rational adaptive interval and critical-pose helpers.

These primitives are pure and geometry-independent so v1 and v2 planners share
sample-key arithmetic, the deterministic adaptive BFS driver, leaf partition
checks, and pose-ranking precedence.
"""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from fractions import Fraction
from typing import Any

from .errors import PlannerError
from .model import GEOMETRY_OVERLAP, Measurement, reliable_failure


def midpoint(lo: Fraction, hi: Fraction) -> Fraction:
    """Exact rational midpoint; never rounds two distinct endpoints together."""
    return (lo + hi) / 2


def require_exact_partition(
    intervals: Iterable[tuple[Fraction | None, Fraction | None]],
    start: Fraction,
    end: Fraction,
) -> None:
    """Raise unless intervals are ordered, non-empty, and exactly cover [start, end]."""
    cursor = start
    for lo, hi in intervals:
        if lo is None or hi is None or lo != cursor or hi <= lo:
            raise PlannerError("adaptive leaves do not form an exact partition of the requested range")
        cursor = hi
    if cursor != end:
        raise PlannerError("adaptive leaves do not cover the full requested range")


@dataclass(frozen=True)
class IntervalContext[SampleT]:
    """One popped interval and its cached/evaluated endpoint and midpoint samples."""

    lo: Fraction
    hi: Fraction
    depth: int
    mid_key: Fraction
    width: float
    lo_sample: SampleT | None
    hi_sample: SampleT | None
    mid_sample: SampleT | None
    budget_exhausted: bool
    midpoint_collision: bool
    displacement: float | None
    max_depth: int


@dataclass(frozen=True)
class IntervalDecision[LeafT]:
    """Classifier result: stop with a leaf payload or request an exact bisection."""

    payload: LeafT | None
    split: bool


def stop_interval[LeafT](payload: LeafT) -> IntervalDecision[LeafT]:
    """Return a terminal classification carrying a caller-defined leaf payload."""
    return IntervalDecision(payload=payload, split=False)


def split_interval() -> IntervalDecision[Any]:
    """Request left-then-right bisection, subject to the driver's maximum depth."""
    return IntervalDecision(payload=None, split=True)


@dataclass(frozen=True)
class IntervalLeaf[LeafT]:
    """Terminal exact-rational interval with a caller-defined classification."""

    lo: Fraction
    hi: Fraction
    depth: int
    payload: LeafT


@dataclass(frozen=True)
class AdaptiveRun[SampleT, LeafT]:
    """Samples evaluated by the driver and its leaves in BFS completion order."""

    samples: dict[Fraction, SampleT]
    leaves: tuple[IntervalLeaf[LeafT], ...]


def run_adaptive_intervals[SampleT, LeafT](
    roots: Sequence[tuple[Fraction, Fraction]],
    *,
    max_depth: int,
    max_evaluations: int,
    evaluate: Callable[[Fraction, int], SampleT],
    classify: Callable[[IntervalContext[SampleT]], IntervalDecision[LeafT]],
    displacement_bound: Callable[[Fraction, Fraction, Fraction, float], float | None] | None = None,
    seeds: Iterable[Fraction] = (),
    seed_respects_budget: bool = True,
    guard_float_collisions: bool = False,
) -> AdaptiveRun[SampleT, LeafT]:
    """Run deterministic breadth-first adaptive subdivision over exact intervals.

    ``evaluate(key, ordinal)`` is called once per distinct key that fits the
    budget; ``ordinal`` is the 1-based sample number. Seeds are evaluated before
    the queue starts, optionally ignoring the budget when a caller pre-seeds a
    path skeleton. ``classify`` inspects endpoints, midpoint, width and the
    optional displacement bound, returning either a leaf or a split request.
    ``displacement_bound(lo, hi, midpoint, width)`` runs only after a midpoint
    exists. The driver enforces exact partition coverage before returning.
    """
    root_list = list(roots)
    if not root_list:
        raise PlannerError("adaptive driver requires at least one root interval")
    if max_depth < 0 or max_evaluations < 0:
        raise PlannerError("adaptive limits must be nonnegative")
    start, end = root_list[0][0], root_list[-1][1]
    require_exact_partition(root_list, start, end)
    samples: dict[Fraction, SampleT] = {}

    def query(key: Fraction) -> tuple[SampleT | None, bool]:
        if key in samples:
            return samples[key], False
        if len(samples) >= max_evaluations:
            return None, True
        sample = evaluate(key, len(samples) + 1)
        samples[key] = sample
        return sample, False

    for key in seeds:
        if key in samples:
            continue
        if seed_respects_budget and len(samples) >= max_evaluations:
            continue
        sample = evaluate(key, len(samples) + 1)
        samples[key] = sample

    queue: deque[tuple[Fraction, Fraction, int]] = deque((lo, hi, 0) for lo, hi in root_list)
    leaves: list[IntervalLeaf[LeafT]] = []
    while queue:
        lo, hi, depth = queue.popleft()
        mid_key = midpoint(lo, hi)
        collision = guard_float_collisions and (float(mid_key) == float(lo) or float(mid_key) == float(hi))
        budget_exhausted = False
        mid_sample: SampleT | None = None
        if not collision:
            mid_sample, budget_exhausted = query(mid_key)
        width = float(hi - lo)
        displacement = (
            displacement_bound(lo, hi, mid_key, width)
            if displacement_bound is not None and mid_sample is not None
            else None
        )
        decision = classify(
            IntervalContext(
                lo=lo,
                hi=hi,
                depth=depth,
                mid_key=mid_key,
                width=width,
                lo_sample=samples.get(lo),
                hi_sample=samples.get(hi),
                mid_sample=mid_sample,
                budget_exhausted=budget_exhausted,
                midpoint_collision=collision,
                displacement=displacement,
                max_depth=max_depth,
            )
        )
        if decision.split:
            if decision.payload is not None:
                raise PlannerError("adaptive classifier returned both a leaf and a split")
            if depth >= max_depth:
                raise PlannerError("adaptive classifier requested a split at the maximum depth")
            queue.append((lo, mid_key, depth + 1))
            queue.append((mid_key, hi, depth + 1))
            continue
        if decision.payload is None:
            raise PlannerError("adaptive classifier returned neither a leaf nor a split")
        leaves.append(IntervalLeaf(lo, hi, depth, decision.payload))

    require_exact_partition(
        ((leaf.lo, leaf.hi) for leaf in sorted(leaves, key=lambda leaf: leaf.lo)),
        start,
        end,
    )
    return AdaptiveRun(samples=samples, leaves=tuple(leaves))


def critical_pose_key(
    m: Measurement, *, use_nonoverlap_volume: bool = False
) -> tuple[bool, bool, float, float, float]:
    """Total order for a representative critical pose.

    Precedence: reliable failure, overlap before other failures, larger measured
    overlap volume, smaller policy gap, earlier coordinate. By default non-overlap
    volume is not used to rank separate poses (matching v1 comparison); v2
    assembly ranking opts into its historical tie-break on any common volume.
    """
    gap = m.gap_for_policy_mm
    overlap = m.geometry_state == GEOMETRY_OVERLAP
    volume = -(m.common_volume_mm3 or 0.0) if (overlap or use_nonoverlap_volume) else 0.0
    return (
        not reliable_failure(m),
        not overlap,
        volume,
        gap if gap is not None else math.inf,
        m.q,
    )


def select_critical(
    samples: Iterable[Measurement], *, use_nonoverlap_volume: bool = False
) -> Measurement | None:
    return min(
        samples,
        key=lambda m: critical_pose_key(m, use_nonoverlap_volume=use_nonoverlap_volume),
        default=None,
    )
