import math

import pytest

from sweepgauge import InputError, Tolerances
from sweepgauge.manufacturing import _directions


@pytest.mark.parametrize("bad", [-0.1, math.inf, math.nan, True, "1", None])
def test_no_negative_or_coerced_bounds(bad):
    with pytest.raises(InputError):
        Tolerances(0, bad, 0)


@pytest.mark.parametrize("degrees", [0, 0.1, 60, 90, 180])
def test_chord_from_endpoint_coordinates(degrees):
    radius = 30
    x = radius * math.cos(math.radians(degrees))
    y = radius * math.sin(math.radians(degrees))
    expected = math.hypot(radius - x, y)
    budget = Tolerances(0.1, 0.2, 0.3, degrees).budget(radius)
    assert budget["index"] == pytest.approx(expected)
    assert budget["total"] == pytest.approx(expected + 0.6)


def test_missing_rotation_bound_and_overflow():
    with pytest.raises(InputError):
        Tolerances(0, 0, 0, 181)
    with pytest.raises(InputError):
        Tolerances(0, 0, 0, 1).budget(None)
    with pytest.raises(InputError):
        Tolerances(1e308, 1e308, 0).budget(None)


def test_advisory_rss_formula_and_additive_upper_bound():
    for bounds, radius in ((Tolerances(0.4, 0.4, 0.3), None), (Tolerances(0.1, 0.2, 0.3, 60), 30)):
        budget = bounds.budget(radius)
        terms = [budget[key] for key in ("moving", "fixed", "placement", "index")]
        expected = math.sqrt(sum(value * value for value in terms))
        assert budget["advisory_rss_mm"] == pytest.approx(expected)
        assert budget["advisory_rss_mm"] <= budget["total"] + 1e-12


@pytest.mark.parametrize("axes", [[], [(0, 0, 0)], [(1, math.nan, 2)], [(1, 2)]])
def test_invalid_directions(axes):
    with pytest.raises(InputError):
        _directions(axes)


def test_signs_and_deduplication():
    assert _directions([(3, 4, 0), (6, 8, 0), (-3, -4, 0)]) == [(0.6, 0.8, 0), (-0.6, -0.8, 0)]
