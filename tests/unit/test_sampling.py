"""Planner properties with closed-form fixtures: no CAD kernel involved."""

from __future__ import annotations

import itertools
import math

from conftest import AnalyticBackend, make_config, slider_truth, sphere_truth

from sweepgauge.analysis import (
    STATUS_FAIL,
    STATUS_SAMPLED_ONLY,
    STATUS_SCREENED,
    STATUS_UNRESOLVED,
    analyze,
)
from sweepgauge.model import (
    LEAF_SCREENED,
    LEAF_UNSCREENED_UNIFORM,
    THRESHOLD_ABOVE,
    THRESHOLD_BELOW,
)


def constant(gap: float) -> object:
    return lambda q: (gap, 0.0, True)


def check_partition(leaves, lo: float, hi: float) -> None:  # type: ignore[no-untyped-def]
    assert leaves
    assert abs(leaves[0].lo - lo) < 1e-12
    assert abs(leaves[-1].hi - hi) < 1e-12
    for a, b in itertools.pairwise(leaves):
        assert abs(a.hi - b.lo) < 1e-12
        assert b.hi > b.lo


def test_uniform_includes_endpoints_and_never_certifies(tmp_path) -> None:  # type: ignore[no-untyped-def]
    cfg = make_config(
        tmp_path, mode="uniform", kind="prismatic", start=0, end=8, intervals=32, max_evaluations=100
    )
    res = analyze(cfg, AnalyticBackend(constant(1.0)))
    qs = sorted(m.q for m in res.samples)
    assert len(qs) == 33
    assert qs[0] == 0.0 and qs[-1] == 8.0
    assert all(leaf.classification == LEAF_UNSCREENED_UNIFORM for leaf in res.leaves)
    assert len(res.leaves) == 32
    check_partition(res.leaves, 0.0, 8.0)
    assert res.status == STATUS_SAMPLED_ONLY
    assert res.exit_code == 3


def test_uniform_first_failure_is_at_expected_grid_point(tmp_path) -> None:  # type: ignore[no-untyped-def]
    cfg = make_config(
        tmp_path, mode="uniform", kind="prismatic", start=0, end=8, intervals=32, max_evaluations=100
    )
    res = analyze(cfg, AnalyticBackend(slider_truth))
    below = [m.q for m in res.samples if m.threshold_state == THRESHOLD_BELOW]
    assert min(below) == 3.0
    assert res.status == STATUS_FAIL


def test_adaptive_screened_slide_and_exact_partition(tmp_path) -> None:  # type: ignore[no-untyped-def]
    cfg = make_config(tmp_path, kind="prismatic", start=0, end=2)
    res = analyze(cfg, AnalyticBackend(slider_truth))
    assert res.status == STATUS_SCREENED
    assert res.exit_code == 0
    check_partition(res.leaves, 0.0, 2.0)
    assert res.counts["evaluations"] <= cfg.sampling.max_evaluations
    assert len({m.q for m in res.samples}) == len(res.samples)


def test_zero_depth_never_screened_on_risk(tmp_path) -> None:  # type: ignore[no-untyped-def]
    cfg = make_config(tmp_path, max_depth=0)
    backend = AnalyticBackend(lambda q: sphere_truth(q), radius=100.1)
    res = analyze(cfg, backend)
    assert res.status != STATUS_SCREENED
    assert all(leaf.classification != LEAF_SCREENED for leaf in res.leaves)
    check_partition(res.leaves, 0.0, 1.0)


def test_tiny_budget_three_does_not_exceed_budget(tmp_path) -> None:  # type: ignore[no-untyped-def]
    cfg = make_config(tmp_path, max_evaluations=3, max_depth=8)
    res = analyze(cfg, AnalyticBackend(lambda q: sphere_truth(q), radius=100.1))
    assert res.counts["evaluations"] == 3
    assert len(res.samples) == 3
    assert res.status != STATUS_SCREENED
    check_partition(res.leaves, 0.0, 1.0)


def test_borderline_and_near_boundary(tmp_path) -> None:  # type: ignore[no-untyped-def]
    for gap, expected in ((0.05, STATUS_UNRESOLVED), (0.0499, STATUS_FAIL), (0.6, STATUS_SCREENED)):
        cfg = make_config(tmp_path, kind="prismatic", start=0, end=1)
        res = analyze(cfg, AnalyticBackend(constant(gap)))
        assert res.status == expected, (gap, res.status)


def test_uniform_misses_interior_overlap_adaptive_finds_it(tmp_path) -> None:  # type: ignore[no-untyped-def]
    uniform = make_config(
        tmp_path / "u", mode="uniform", kind="revolute", start=0, end=1, intervals=1, max_evaluations=3
    )
    adaptive = make_config(tmp_path / "a", kind="revolute", start=0, end=1)
    u = analyze(uniform, AnalyticBackend(lambda q: sphere_truth(q), radius=100.1))
    a = analyze(adaptive, AnalyticBackend(lambda q: sphere_truth(q), radius=100.1))
    assert u.status == STATUS_SAMPLED_ONLY  # endpoints alone miss the event
    assert a.status == STATUS_FAIL
    assert any(leaf.classification.endswith("WITNESS") for leaf in a.leaves)
    assert any(m.q == 0.375 for m in a.samples)


def test_same_sample_budget_comparison(tmp_path) -> None:  # type: ignore[no-untyped-def]
    uniform = make_config(
        tmp_path / "u",
        mode="uniform",
        kind="revolute",
        start=0,
        end=1,
        intervals=4,
        max_evaluations=5,
    )
    adaptive = make_config(tmp_path / "a", kind="revolute", start=0, end=1, max_evaluations=5)
    u = analyze(uniform, AnalyticBackend(lambda q: sphere_truth(q), radius=100.1))
    a = analyze(adaptive, AnalyticBackend(lambda q: sphere_truth(q), radius=100.1))
    assert len(u.samples) == len(a.samples) == 5
    assert u.status == a.status == STATUS_FAIL


def test_radius_underestimate_can_false_screen(tmp_path) -> None:  # type: ignore[no-untyped-def]
    cfg = make_config(tmp_path, max_depth=0)
    good = analyze(cfg, AnalyticBackend(constant(0.5), radius=100.0))
    underestimated = analyze(cfg, AnalyticBackend(constant(0.5), radius=0.01))
    assert good.status == STATUS_UNRESOLVED
    assert underestimated.status == STATUS_SCREENED


def test_full_turn_partition_and_screening(tmp_path) -> None:  # type: ignore[no-untyped-def]
    cfg = make_config(tmp_path, start=0, end=360, max_depth=8, max_evaluations=4097)
    res = analyze(cfg, AnalyticBackend(constant(10.0), radius=100.0))
    assert res.status == STATUS_SCREENED
    check_partition(res.leaves, 0.0, 360.0)
    assert all(m.q <= 360.0 for m in res.samples)


def test_failing_measurement_creates_no_screen(tmp_path) -> None:  # type: ignore[no-untyped-def]
    def truth(q: float) -> tuple[float, float, bool]:
        return (0.6, 0.0, abs(q - 0.25) > 1e-12)

    cfg = make_config(tmp_path, kind="revolute", start=0, end=1, max_depth=4, max_evaluations=64)
    res = analyze(cfg, AnalyticBackend(truth, radius=100.1))
    assert res.status != STATUS_SCREENED
    assert res.counts["evaluations"] <= 64
    check_partition(res.leaves, 0.0, 1.0)


def test_deterministic_output(tmp_path) -> None:  # type: ignore[no-untyped-def]
    cfg = make_config(tmp_path / "c", kind="revolute", start=0, end=1)
    a = analyze(cfg, AnalyticBackend(lambda q: sphere_truth(q), radius=100.1))
    b = analyze(cfg, AnalyticBackend(lambda q: sphere_truth(q), radius=100.1))
    assert a.to_json_ready() == b.to_json_ready()
    assert [m.pose_id for m in a.samples] == [m.pose_id for m in b.samples]


def test_transition_bracket_recorded(tmp_path) -> None:  # type: ignore[no-untyped-def]
    cfg = make_config(
        tmp_path, kind="prismatic", start=0, end=8, mode="uniform", intervals=32, max_evaluations=100
    )
    res = analyze(cfg, AnalyticBackend(slider_truth))
    assert res.brackets
    assert any(b.lo_state == THRESHOLD_ABOVE and b.hi_state == THRESHOLD_BELOW for b in res.brackets)


def test_bounding_assumption_note_present(tmp_path) -> None:  # type: ignore[no-untyped-def]
    cfg = make_config(tmp_path, kind="revolute", start=0, end=1)
    res = analyze(cfg, AnalyticBackend(lambda q: sphere_truth(q), radius=100.1))
    assert any("assumption" in note for note in res.uncertainties)


def test_displacement_formula_matches_chord(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from sweepgauge.motion import displacement_bound

    cfg = make_config(tmp_path, start=0, end=360)
    d = displacement_bound(cfg.motion, 100.0, 90.0)
    assert d is not None and math.isclose(d, 2 * 100.0 * math.sin(math.radians(22.5)), rel_tol=1e-12)
