"""Immutable public records and pure classification logic.

No native objects and no process effects live here.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from fractions import Fraction
from math import isfinite
from pathlib import Path
from typing import Any

GEOMETRY_SEPARATED = "SEPARATED"
GEOMETRY_OVERLAP = "OVERLAP"
GEOMETRY_CONTACT = "CONTACT_OR_UNRESOLVED_OVERLAP"
GEOMETRY_INDETERMINATE = "INDETERMINATE"

THRESHOLD_ABOVE = "ABOVE"
THRESHOLD_BELOW = "BELOW"
THRESHOLD_BORDERLINE = "BORDERLINE"
THRESHOLD_UNKNOWN = "UNKNOWN"

LEAF_SCREENED = "SCREENED_UNDER_ASSUMPTIONS"
LEAF_WITNESS = "WITNESS"
LEAF_UNRESOLVED = "UNRESOLVED"
LEAF_UNSCREENED_UNIFORM = "UNSCREENED_UNIFORM"


@dataclass(frozen=True)
class PartRef:
    path: Path
    id: str
    file: str
    digest: str

    def normalized(self) -> dict[str, Any]:
        return {"id": self.id, "file": self.file, "sha256": self.digest}


@dataclass(frozen=True)
class MotionConfig:
    kind: str  # revolute | prismatic
    origin_mm: tuple[float, float, float]
    axis: tuple[float, float, float]
    start: float
    end: float
    coordinate_unit: str  # deg | mm

    @property
    def span(self) -> float:
        return self.end - self.start

    def normalized(self) -> dict[str, Any]:
        if self.kind == "revolute":
            return {
                "kind": self.kind,
                "origin_mm": list(self.origin_mm),
                "axis": list(self.axis),
                "start_deg": self.start,
                "end_deg": self.end,
            }
        return {
            "kind": self.kind,
            "axis": list(self.axis),
            "start_mm": self.start,
            "end_mm": self.end,
        }


@dataclass(frozen=True)
class SamplingConfig:
    mode: str  # uniform | adaptive
    max_depth: int
    max_evaluations: int
    min_span: float
    min_span_unit: str
    intervals: int | None = None

    def normalized(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "mode": self.mode,
            "max_evaluations": self.max_evaluations,
        }
        if self.mode == "adaptive":
            d["max_depth"] = self.max_depth
            d[f"min_span_{self.min_span_unit}"] = self.min_span
        else:
            d["intervals"] = self.intervals
        return d


@dataclass(frozen=True)
class ChecksConfig:
    required_gap_mm: float
    numerical_allowance_mm: float
    contact_band_mm: float
    volume_tolerance_mm3: float
    clearance_key: str = "required_gap_mm"

    def normalized(self) -> dict[str, Any]:
        return {
            self.clearance_key: self.required_gap_mm,
            "numerical_allowance_mm": self.numerical_allowance_mm,
            "contact_band_mm": self.contact_band_mm,
            "volume_tolerance_mm3": self.volume_tolerance_mm3,
        }


@dataclass(frozen=True)
class Config:
    source_dir: Path
    config_file: Path
    name: str
    units: str
    moving: PartRef
    fixed: PartRef
    motion: MotionConfig
    sampling: SamplingConfig
    checks: ChecksConfig

    def normalized(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "name": self.name,
            "units": self.units,
            "moving": self.moving.normalized(),
            "fixed": self.fixed.normalized(),
            "motion": self.motion.normalized(),
            "sampling": self.sampling.normalized(),
            "checks": self.checks.normalized(),
        }


@dataclass(frozen=True)
class WitnessPoint:
    moving: tuple[float, float, float] | None
    fixed: tuple[float, float, float] | None

    def normalized(self) -> dict[str, Any]:
        return {
            "moving_mm": list(self.moving) if self.moving else None,
            "fixed_mm": list(self.fixed) if self.fixed else None,
        }


@dataclass(frozen=True)
class RawMeasurement:
    """Kernel evidence only. Policy is applied by :func:`classify_measurement`."""

    pose_id: str
    q: float
    distance_mm: float | None
    common_volume_mm3: float | None
    inner_solution: bool | None
    witness: WitnessPoint | None
    query_ok: bool
    error_code: str | None
    reason: str | None
    transform: tuple[tuple[float, float, float, float], ...]
    quality_flags: tuple[str, ...] = ()
    volume_integration_estimate: float | None = None
    volume_unresolved: bool = False


@dataclass(frozen=True)
class Measurement:
    pose_id: str
    q: float
    raw_distance_mm: float | None
    common_volume_mm3: float | None
    inner_solution: bool | None
    witness: WitnessPoint | None
    gap_for_policy_mm: float | None
    geometry_state: str
    threshold_state: str
    trust_distance: bool
    query_ok: bool
    error_code: str | None
    reason: str | None
    transform: tuple[tuple[float, float, float, float], ...]
    quality_flags: tuple[str, ...] = ()
    volume_integration_estimate: float | None = None
    volume_unresolved: bool = False

    def normalized(self) -> dict[str, Any]:
        return {
            "pose_id": self.pose_id,
            "q": self.q,
            "q_unit": "deg",
            "raw_distance_mm": self.raw_distance_mm,
            "common_volume_mm3": self.common_volume_mm3,
            "volume_integration_estimate": self.volume_integration_estimate,
            "volume_unresolved": self.volume_unresolved,
            "inner_solution": self.inner_solution,
            "witness": self.witness.normalized() if self.witness else None,
            "gap_for_policy_mm": self.gap_for_policy_mm,
            "geometry_state": self.geometry_state,
            "threshold_state": self.threshold_state,
            "trust_distance": self.trust_distance,
            "query_ok": self.query_ok,
            "error_code": self.error_code,
            "reason": self.reason,
            "transform_row_major": [list(row) for row in self.transform],
            "quality_flags": list(self.quality_flags),
        }


def reliable_failure(m: Measurement) -> bool:
    return (
        m.query_ok
        and m.trust_distance
        and (m.geometry_state == GEOMETRY_OVERLAP or m.threshold_state == THRESHOLD_BELOW)
    )


def positive_overlap(m: Measurement, checks: ChecksConfig) -> bool:
    return (
        m.query_ok
        and m.common_volume_mm3 is not None
        and m.common_volume_mm3 > checks.volume_tolerance_mm3
        and m.geometry_state == GEOMETRY_OVERLAP
    )


def classify_measurement(raw: RawMeasurement, checks: ChecksConfig) -> Measurement:
    """Turn raw kernel evidence into geometry and threshold states.

    The numerical allowance is an *assumption supplied by the user*, not a
    certified kernel error bound. Equality is deliberately borderline.
    """
    g = checks.required_gap_mm
    e = checks.numerical_allowance_mm
    band = checks.contact_band_mm
    vtol = checks.volume_tolerance_mm3
    d = raw.distance_mm
    v = raw.common_volume_mm3

    def threshold_of(value: float) -> str:
        # An exact surface kiss (zero separation, zero overlap volume) is a
        # deterministic requirement failure whenever any nonnegative clearance
        # is requested, including a zero-clearance requirement.
        if value == 0.0 and g >= 0.0:
            return THRESHOLD_BELOW
        if value + e < g:
            return THRESHOLD_BELOW
        if value - e > g:
            return THRESHOLD_ABOVE
        return THRESHOLD_BORDERLINE

    # An unresolved overlap magnitude must not erase a trustworthy distance
    # violation, nor may it be presented as a quantified overlap.
    if raw.volume_unresolved and raw.query_ok and d is not None and isfinite(d) and d >= 0.0:
        return Measurement(
            pose_id=raw.pose_id,
            q=raw.q,
            raw_distance_mm=d,
            common_volume_mm3=None,
            inner_solution=raw.inner_solution,
            witness=None,
            gap_for_policy_mm=d,
            geometry_state=GEOMETRY_INDETERMINATE,
            threshold_state=threshold_of(d),
            trust_distance=True,
            query_ok=True,
            error_code=raw.error_code or "VOLUME_UNRESOLVED",
            reason=raw.reason or "common-volume integration is unresolved; distance evidence retained",
            transform=raw.transform,
            quality_flags=(*raw.quality_flags, "VOLUME_UNRESOLVED"),
            volume_integration_estimate=raw.volume_integration_estimate,
            volume_unresolved=True,
        )

    finite_values = (
        raw.query_ok
        and d is not None
        and v is not None
        and isfinite(d)
        and isfinite(v)
        and d >= 0.0
        and v >= 0.0
    )
    if not finite_values:
        return Measurement(
            pose_id=raw.pose_id,
            q=raw.q,
            raw_distance_mm=d if d is not None and isfinite(d) else None,
            common_volume_mm3=v if v is not None and isfinite(v) else None,
            inner_solution=raw.inner_solution,
            witness=None,
            gap_for_policy_mm=None,
            geometry_state=GEOMETRY_INDETERMINATE,
            threshold_state=THRESHOLD_UNKNOWN,
            trust_distance=False,
            query_ok=False,
            error_code=raw.error_code or "NONFINITE_MEASUREMENT",
            reason=raw.reason or "query failed or produced a nonfinite/invalid value",
            transform=raw.transform,
            quality_flags=raw.quality_flags,
            volume_integration_estimate=raw.volume_integration_estimate,
            volume_unresolved=raw.volume_unresolved,
        )

    assert d is not None and v is not None  # narrowed above

    # A clearly positive unsigned distance together with a meaningful common
    # volume is a contradiction. Keep both readings, trust neither for screening.
    contradictory = d > band and v > vtol
    if contradictory:
        return Measurement(
            pose_id=raw.pose_id,
            q=raw.q,
            raw_distance_mm=d,
            common_volume_mm3=v,
            inner_solution=raw.inner_solution,
            witness=raw.witness,
            gap_for_policy_mm=None,
            geometry_state=GEOMETRY_INDETERMINATE,
            threshold_state=THRESHOLD_UNKNOWN,
            trust_distance=False,
            query_ok=True,
            error_code="CONTRADICTORY_EVIDENCE",
            reason="positive surface distance and positive common volume disagree",
            transform=raw.transform,
            quality_flags=(*raw.quality_flags, "CONTRADICTION"),
            volume_integration_estimate=raw.volume_integration_estimate,
            volume_unresolved=raw.volume_unresolved,
        )

    near_cutoff = (
        v > vtol
        and raw.volume_integration_estimate is not None
        and v - raw.volume_integration_estimate * v <= vtol
    )
    if near_cutoff:
        state = GEOMETRY_CONTACT
        gap = d
        flags = (*raw.quality_flags, "VOLUME_NEAR_CUTOFF")
    elif v > vtol:
        state = GEOMETRY_OVERLAP
        gap = 0.0
        flags = raw.quality_flags
    elif d <= band:
        state = GEOMETRY_CONTACT
        gap = d
        flags = raw.quality_flags
    else:
        state = GEOMETRY_SEPARATED
        gap = d
        flags = raw.quality_flags

    threshold = threshold_of(gap)

    return Measurement(
        pose_id=raw.pose_id,
        q=raw.q,
        raw_distance_mm=d,
        common_volume_mm3=v,
        inner_solution=raw.inner_solution,
        witness=raw.witness,
        gap_for_policy_mm=gap,
        geometry_state=state,
        threshold_state=threshold,
        trust_distance=True,
        query_ok=True,
        error_code="VOLUME_NEAR_CUTOFF" if near_cutoff else raw.error_code,
        reason=(
            "common volume is within integration uncertainty of the reporting cutoff"
            if near_cutoff
            else raw.reason
        ),
        transform=raw.transform,
        quality_flags=flags,
        volume_integration_estimate=raw.volume_integration_estimate,
        volume_unresolved=raw.volume_unresolved,
    )


@dataclass(frozen=True)
class Leaf:
    lo: float
    hi: float
    depth: int
    classification: str
    midpoint_id: str | None
    radius_mm: float | None
    displacement_mm: float | None
    allowance_mm: float
    lower_estimate_mm: float | None
    witness_ids: tuple[str, ...]
    reason: str | None
    exact_lo: Fraction | None = field(default=None, compare=False, repr=False)
    exact_hi: Fraction | None = field(default=None, compare=False, repr=False)

    def normalized(self) -> dict[str, Any]:
        return {
            "lo": self.lo,
            "hi": self.hi,
            "depth": self.depth,
            "classification": self.classification,
            "midpoint_id": self.midpoint_id,
            "radius_mm": self.radius_mm,
            "displacement_mm": self.displacement_mm,
            "allowance_mm": self.allowance_mm,
            "lower_estimate_mm": self.lower_estimate_mm,
            "witness_ids": list(self.witness_ids),
            "reason": self.reason,
        }


@dataclass(frozen=True)
class Bracket:
    lo_q: float
    hi_q: float
    lo_state: str
    hi_state: str
    lo_pose_id: str
    hi_pose_id: str

    def normalized(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class Sweep:
    samples: dict[float, Measurement]
    leaves: tuple[Leaf, ...]
    query_count: int
    plan: dict[str, Any]


def sanitize(obj: Any) -> Any:
    """Normalize -0.0, reject nonstandard JSON numbers, make records JSON-safe."""
    if isinstance(obj, float):
        if not isfinite(obj):
            raise ValueError(f"non-finite value cannot be serialized: {obj}")
        return 0.0 if obj == 0.0 else obj
    if isinstance(obj, Path):
        return str(obj)
    if isinstance(obj, Fraction):
        return float(obj)
    if isinstance(obj, dict):
        return {str(k): sanitize(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [sanitize(v) for v in obj]
    if hasattr(obj, "normalized"):
        return sanitize(obj.normalized())
    if hasattr(obj, "__dataclass_fields__"):
        return sanitize(asdict(obj))
    if isinstance(obj, (str, int, bool)) or obj is None:
        return obj
    raise TypeError(f"cannot serialize {type(obj)!r}")
