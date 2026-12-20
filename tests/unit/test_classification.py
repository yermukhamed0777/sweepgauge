"""Geometry evidence versus policy classification."""

from __future__ import annotations

from sweepgauge.model import (
    GEOMETRY_CONTACT,
    GEOMETRY_INDETERMINATE,
    GEOMETRY_OVERLAP,
    GEOMETRY_SEPARATED,
    THRESHOLD_ABOVE,
    THRESHOLD_BELOW,
    THRESHOLD_BORDERLINE,
    THRESHOLD_UNKNOWN,
    ChecksConfig,
    RawMeasurement,
    classify_measurement,
    sanitize,
)

IDENTITY = ((1.0, 0.0, 0.0, 0.0), (0.0, 1.0, 0.0, 0.0), (0.0, 0.0, 1.0, 0.0), (0.0, 0.0, 0.0, 1.0))


def raw(distance: float | None, volume: float | None, **kw) -> RawMeasurement:  # type: ignore[no-untyped-def]
    return RawMeasurement(
        pose_id="p0001",
        q=0.0,
        distance_mm=distance,
        common_volume_mm3=volume,
        inner_solution=False,
        witness=None,
        query_ok=kw.pop("query_ok", True),
        error_code=kw.pop("error_code", None),
        reason=kw.pop("reason", None),
        transform=IDENTITY,
        quality_flags=(),
    )


def test_separated_above() -> None:
    cfg = make_config_checks()
    m = classify_measurement(raw(0.2, 0.0), cfg)
    assert m.geometry_state == GEOMETRY_SEPARATED
    assert m.threshold_state == THRESHOLD_ABOVE
    assert m.gap_for_policy_mm == 0.2


def test_near_zero_distance_is_below_even_without_volume() -> None:
    m = classify_measurement(raw(0.0, 0.0), make_config_checks())
    assert m.geometry_state == GEOMETRY_CONTACT
    assert m.threshold_state == THRESHOLD_BELOW
    assert m.trust_distance is True


def test_overlap_gap_forced_zero() -> None:
    m = classify_measurement(raw(0.0, 1e-5), make_config_checks())
    assert m.geometry_state == GEOMETRY_OVERLAP
    assert m.gap_for_policy_mm == 0.0
    assert m.threshold_state == THRESHOLD_BELOW


def test_contradiction_is_unknown() -> None:
    m = classify_measurement(raw(0.5, 1e-5), make_config_checks())
    assert m.geometry_state == GEOMETRY_INDETERMINATE
    assert m.threshold_state == THRESHOLD_UNKNOWN
    assert not m.trust_distance


def test_failed_query_is_unknown() -> None:
    m = classify_measurement(raw(None, None, query_ok=False, error_code="X"), make_config_checks())
    assert m.geometry_state == GEOMETRY_INDETERMINATE
    assert m.threshold_state == THRESHOLD_UNKNOWN


def test_equality_is_borderline() -> None:
    cfg = ChecksConfig(0.05, 1e-6, 1e-6, 1e-9)
    m = classify_measurement(raw(0.05, 0.0), cfg)
    assert m.threshold_state == THRESHOLD_BORDERLINE
    m2 = classify_measurement(raw(0.049, 0.0), cfg)
    assert m2.threshold_state == THRESHOLD_BELOW


def test_volume_units_not_interchangeable_with_distance() -> None:
    cfg = ChecksConfig(0.05, 1e-6, 1e-6, 1e-9)
    # A volume of 0.02 mm^3 is far above the cutoff but says nothing about a 0.02 mm gap.
    m = classify_measurement(raw(2.0, 0.02), cfg)
    assert m.geometry_state == GEOMETRY_INDETERMINATE
    assert m.common_volume_mm3 == 0.02


def test_sanitize_rejects_nonfinite_and_normalizes_negative_zero() -> None:
    assert sanitize(-0.0) == 0.0
    try:
        sanitize(float("inf"))
    except ValueError:
        pass
    else:
        raise AssertionError("non-finite value must be rejected")


def make_config_checks() -> ChecksConfig:
    return ChecksConfig(0.05, 1e-6, 1e-6, 1e-9)
