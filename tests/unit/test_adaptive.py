"""Shared exact-rational interval and critical-pose ranking helpers."""

from __future__ import annotations

import ast
from fractions import Fraction
from pathlib import Path

import pytest

from sweepgauge.adaptive import (
    IntervalContext,
    IntervalDecision,
    critical_pose_key,
    midpoint,
    require_exact_partition,
    run_adaptive_intervals,
    select_critical,
    split_interval,
    stop_interval,
)
from sweepgauge.errors import PlannerError
from sweepgauge.model import (
    GEOMETRY_OVERLAP,
    GEOMETRY_SEPARATED,
    THRESHOLD_ABOVE,
    THRESHOLD_BELOW,
    Measurement,
)

IDENTITY = ((1.0, 0.0, 0.0, 0.0), (0.0, 1.0, 0.0, 0.0), (0.0, 0.0, 1.0, 0.0), (0.0, 0.0, 0.0, 1.0))


def measurement(
    q: float,
    *,
    geometry: str = GEOMETRY_SEPARATED,
    threshold: str = THRESHOLD_ABOVE,
    gap: float | None = 1.0,
    volume: float | None = None,
    query_ok: bool = True,
    trust: bool = True,
) -> Measurement:
    return Measurement(
        pose_id=f"p{q}",
        q=q,
        raw_distance_mm=gap,
        common_volume_mm3=volume,
        inner_solution=None,
        witness=None,
        gap_for_policy_mm=gap,
        geometry_state=geometry,
        threshold_state=threshold,
        trust_distance=trust,
        query_ok=query_ok,
        error_code=None,
        reason=None,
        transform=IDENTITY,
    )


def test_midpoint_never_rounds_to_endpoint_under_deep_subdivision() -> None:
    lo = Fraction(1)
    hi = Fraction(1) + Fraction(1, 2**60)
    mid = midpoint(lo, hi)
    assert mid != lo and mid != hi
    # The exact key is still unique even though a float key would collide.
    assert float(mid) == float(lo)


def test_repeated_midpoints_remain_unique_beyond_float_precision() -> None:
    lo, hi = Fraction(0), Fraction(1, 3)
    keys = {lo, hi}
    for _ in range(80):
        mid = midpoint(lo, hi)
        assert mid not in keys
        keys.add(mid)
        hi = mid
    assert len(keys) == 82


@pytest.mark.parametrize("segments", [3, 5, 7])
def test_non_dyadic_segment_partition_subdivides_without_collisions(segments: int) -> None:
    intervals = [(Fraction(i, segments), Fraction(i + 1, segments)) for i in range(segments)]
    keys = {lo for lo, _ in intervals} | {intervals[-1][1]}
    for _ in range(8):
        next_intervals = []
        for lo, hi in intervals:
            mid = midpoint(lo, hi)
            assert mid not in keys
            keys.add(mid)
            next_intervals.extend(((lo, mid), (mid, hi)))
        intervals = next_intervals
    assert len(keys) == segments * 2**8 + 1
    require_exact_partition(intervals, Fraction(0), Fraction(1))


def test_exact_partition_rejects_gaps_overlaps_and_incomplete_coverage() -> None:
    one_third, two_thirds = Fraction(1, 3), Fraction(2, 3)
    require_exact_partition([(Fraction(0), one_third), (one_third, Fraction(1))], Fraction(0), Fraction(1))
    with pytest.raises(PlannerError):
        require_exact_partition(
            [(Fraction(0), one_third), (two_thirds, Fraction(1))], Fraction(0), Fraction(1)
        )
    with pytest.raises(PlannerError):
        require_exact_partition(
            [(Fraction(0), two_thirds), (one_third, Fraction(1))], Fraction(0), Fraction(1)
        )
    with pytest.raises(PlannerError):
        require_exact_partition([(Fraction(0), one_third)], Fraction(0), Fraction(1))
    with pytest.raises(PlannerError):
        require_exact_partition(
            [(Fraction(0), Fraction(1, 2)), (Fraction(1, 2), Fraction(1))], Fraction(0), one_third
        )


def test_critical_pose_prefers_reliable_overlap_over_other_failures() -> None:
    overlap = measurement(0.5, geometry=GEOMETRY_OVERLAP, threshold=THRESHOLD_BELOW, gap=0.0, volume=2.0)
    gap_failure = measurement(0.1, threshold=THRESHOLD_BELOW, gap=0.0)
    clear = measurement(0.2, gap=2.0)
    assert select_critical([clear, gap_failure, overlap]) is overlap


def test_critical_pose_prefers_largest_overlap_then_gap_then_earliest_q() -> None:
    small = measurement(0.1, geometry=GEOMETRY_OVERLAP, threshold=THRESHOLD_BELOW, gap=0.0, volume=1.0)
    large_late = measurement(0.75, geometry=GEOMETRY_OVERLAP, threshold=THRESHOLD_BELOW, gap=0.0, volume=2.0)
    large_early = measurement(0.25, geometry=GEOMETRY_OVERLAP, threshold=THRESHOLD_BELOW, gap=0.0, volume=2.0)
    assert select_critical([small, large_late, large_early]) is large_early


def test_critical_pose_gap_ties_choose_earliest_coordinate() -> None:
    later = measurement(0.75, threshold=THRESHOLD_BELOW, gap=0.0)
    earlier = measurement(0.25, threshold=THRESHOLD_BELOW, gap=0.0)
    assert select_critical([later, earlier]) is earlier


def test_critical_pose_ignores_non_overlap_volume() -> None:
    noisy_late = measurement(0.7, gap=0.4, volume=0.9)
    quiet_early = measurement(0.2, gap=0.4, volume=0.1)
    tighter = measurement(0.8, gap=0.3, volume=0.01)
    assert critical_pose_key(quiet_early) < critical_pose_key(noisy_late)
    assert select_critical([noisy_late, quiet_early, tighter]) is tighter


def test_critical_pose_assembly_mode_uses_non_overlap_volume_tie_break() -> None:
    noisy_late = measurement(0.7, gap=0.4, volume=0.9)
    quiet_early = measurement(0.2, gap=0.4, volume=0.1)
    assert select_critical([quiet_early, noisy_late], use_nonoverlap_volume=True) is noisy_late
    assert select_critical([quiet_early, noisy_late], use_nonoverlap_volume=False) is quiet_early


def test_critical_pose_requires_reliable_failure_before_overlap_flag() -> None:
    untrusted_overlap = measurement(
        0.5,
        geometry=GEOMETRY_OVERLAP,
        threshold=THRESHOLD_BELOW,
        gap=None,
        volume=2.0,
        query_ok=False,
        trust=False,
    )
    trusted_failure = measurement(0.1, threshold=THRESHOLD_BELOW, gap=0.0)
    assert select_critical([untrusted_overlap, trusted_failure]) is trusted_failure
    assert select_critical([]) is None


def test_shared_driver_budget_exhaustion_skips_midpoint_evaluation() -> None:
    evaluated: list[tuple[Fraction, int]] = []

    def evaluate(key: Fraction, ordinal: int) -> str:
        evaluated.append((key, ordinal))
        return f"s{ordinal}"

    def classify(context: IntervalContext[str]) -> IntervalDecision[str]:
        assert context.mid_sample is None
        assert context.budget_exhausted and not context.midpoint_collision
        return stop_interval("budgeted")

    run = run_adaptive_intervals(
        [(Fraction(0), Fraction(1))],
        max_depth=4,
        max_evaluations=2,
        evaluate=evaluate,
        classify=classify,
        seeds=(Fraction(0), Fraction(1)),
    )
    assert evaluated == [(Fraction(0), 1), (Fraction(1), 2)]
    assert Fraction(1, 2) not in run.samples
    assert len(run.leaves) == 1
    assert (run.leaves[0].lo, run.leaves[0].hi) == (Fraction(0), Fraction(1))


def test_shared_driver_zero_depth_stops_at_root_and_rejects_split() -> None:
    seen: list[tuple[int, Fraction]] = []

    def classify(context: IntervalContext[str]) -> IntervalDecision[str]:
        seen.append((context.depth, context.mid_key))
        return stop_interval("root")

    run = run_adaptive_intervals(
        [(Fraction(0), Fraction(1))],
        max_depth=0,
        max_evaluations=4,
        evaluate=lambda key, ordinal: str(key),
        classify=classify,
        seeds=(Fraction(0), Fraction(1)),
    )
    assert seen == [(0, Fraction(1, 2))]
    assert len(run.leaves) == 1 and run.leaves[0].depth == 0
    with pytest.raises(PlannerError):
        run_adaptive_intervals(
            [(Fraction(0), Fraction(1))],
            max_depth=0,
            max_evaluations=4,
            evaluate=lambda key, ordinal: str(key),
            classify=lambda context: split_interval(),
        )


def test_shared_driver_passes_displacement_and_detects_inconsistent_gap() -> None:
    gaps = {Fraction(0): 1.0, Fraction(1): 1.0, Fraction(1, 2): 4.0}
    allowance = 0.001

    def classify(context: IntervalContext[float]) -> IntervalDecision[dict[str, object]]:
        assert context.mid_sample is not None
        displacement = context.displacement
        assert displacement is not None and displacement == 0.01
        end_gaps = (context.lo_sample, context.hi_sample)
        inconsistent = any(
            gap is not None and abs(gap - context.mid_sample) > displacement + 2 * allowance
            for gap in end_gaps
        )
        if inconsistent:
            return stop_interval(
                {"state": "INCONSISTENT", "lower": context.mid_sample - displacement - allowance}
            )
        return split_interval()

    run = run_adaptive_intervals(
        [(Fraction(0), Fraction(1))],
        max_depth=4,
        max_evaluations=4,
        evaluate=lambda key, ordinal: gaps[key],
        classify=classify,
        displacement_bound=lambda lo, hi, mid, width: 0.01,
        seeds=(Fraction(0), Fraction(1)),
    )
    assert len(run.leaves) == 1
    assert run.leaves[0].payload["state"] == "INCONSISTENT"
    assert run.leaves[0].payload["lower"] == pytest.approx(3.989)
    assert Fraction(1, 2) in run.samples


def test_shared_driver_finds_interior_only_event_and_partitions_exactly() -> None:
    event = Fraction(3, 8)

    def classify(context: IntervalContext[Fraction]) -> IntervalDecision[str]:
        if context.mid_sample == event:
            return stop_interval("witness")
        if context.depth < context.max_depth:
            return split_interval()
        return stop_interval("unresolved")

    run = run_adaptive_intervals(
        [(Fraction(0), Fraction(1))],
        max_depth=2,
        max_evaluations=32,
        evaluate=lambda key, ordinal: key,
        classify=classify,
        seeds=(Fraction(0), Fraction(1)),
    )
    leaves = sorted(run.leaves, key=lambda leaf: leaf.lo)
    require_exact_partition(((leaf.lo, leaf.hi) for leaf in leaves), Fraction(0), Fraction(1))
    witnesses = [leaf for leaf in leaves if leaf.payload == "witness"]
    assert len(witnesses) == 1
    assert (witnesses[0].lo, witnesses[0].hi, witnesses[0].depth) == (
        Fraction(1, 4),
        Fraction(1, 2),
        2,
    )
    assert run.samples[Fraction(0)] != event and run.samples[Fraction(1)] != event
    assert run.samples[event] == event
    assert len(leaves) == 4


def test_shared_driver_uses_deterministic_breadth_first_order() -> None:
    visited: list[tuple[Fraction, Fraction, int]] = []
    evaluated: list[Fraction] = []

    def evaluate(key: Fraction, ordinal: int) -> int:
        assert ordinal == len(evaluated) + 1
        evaluated.append(key)
        return ordinal

    def classify(context: IntervalContext[int]) -> IntervalDecision[int]:
        visited.append((context.lo, context.hi, context.depth))
        if context.depth < context.max_depth:
            return split_interval()
        return stop_interval(context.depth)

    run = run_adaptive_intervals(
        [(Fraction(0), Fraction(1)), (Fraction(1), Fraction(2))],
        max_depth=1,
        max_evaluations=32,
        evaluate=evaluate,
        classify=classify,
        seeds=(Fraction(0), Fraction(1), Fraction(2)),
    )
    assert visited == [
        (Fraction(0), Fraction(1), 0),
        (Fraction(1), Fraction(2), 0),
        (Fraction(0), Fraction(1, 2), 1),
        (Fraction(1, 2), Fraction(1), 1),
        (Fraction(1), Fraction(3, 2), 1),
        (Fraction(3, 2), Fraction(2), 1),
    ]
    assert evaluated == [
        Fraction(0),
        Fraction(1),
        Fraction(2),
        Fraction(1, 2),
        Fraction(3, 2),
        Fraction(1, 4),
        Fraction(3, 4),
        Fraction(5, 4),
        Fraction(7, 4),
    ]
    leaves = sorted(run.leaves, key=lambda leaf: leaf.lo)
    require_exact_partition(((leaf.lo, leaf.hi) for leaf in leaves), Fraction(0), Fraction(2))
    assert len(leaves) == 4 and all(leaf.depth == 1 for leaf in leaves)


def test_shared_driver_rejects_nonpartition_roots() -> None:
    with pytest.raises(PlannerError):
        run_adaptive_intervals(
            [(Fraction(0), Fraction(1, 2)), (Fraction(3, 4), Fraction(1))],
            max_depth=0,
            max_evaluations=2,
            evaluate=lambda key, ordinal: ordinal,
            classify=lambda context: stop_interval(0),
        )


def test_adaptive_driver_and_sampling_never_import_ocp() -> None:
    root = Path(__file__).resolve().parents[2] / "src" / "sweepgauge"
    for filename in ("adaptive.py", "sampling.py"):
        source = (root / filename).read_text(encoding="utf8")
        tree = ast.parse(source)
        modules: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module is not None:
                modules.append(node.module)
        assert not any(module == "OCP" or module.startswith("OCP.") for module in modules)
        assert "OCP" not in source
