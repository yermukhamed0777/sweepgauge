"""Geometry backend protocol: pure data crosses this boundary, native objects do not."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from ..model import Config, RawMeasurement


@dataclass(frozen=True)
class ImportMetadata:
    id: str
    file: str
    sha256: str
    normalized_units: str
    declared_units: tuple[str, ...]
    system_length_unit: float
    solid_count: int
    volume_mm3: float
    aabb_mm: tuple[float, float, float, float, float, float]
    model_tolerance_mm: float | None
    warnings: tuple[str, ...]
    transfer_count: int
    root_count: int
    max_topology_tolerance_mm: float | None = None
    step_uncertainty_mm: float | None = None
    tolerance_method: str = ""
    bound_method: str = "aabb_corner"


@dataclass(frozen=True)
class PreparedGeometry:
    radius_mm: float | None
    moving: ImportMetadata
    fixed: ImportMetadata
    native: Any  # opaque adapter-owned object; never serialized


class GeometryBackend(Protocol):
    def prepare(self, config: Config) -> PreparedGeometry: ...

    def measure(self, prepared: PreparedGeometry, q: float, pose_id: str) -> RawMeasurement: ...

    def export_pose(
        self, prepared: PreparedGeometry, q: float, moving_path: Path, fixed_path: Path
    ) -> None: ...


class AssemblyLoader(Protocol):
    """Reserved seam for loaders returning prepared geometry and part IDs.

    Version 1 accepts two single-solid STEP files in a common world frame.
    XDE multi-solid import lives in ``geometry.xde``: it bakes placements into
    separate single-solid files and writes a fixed-joint v2 manifest instead of
    feeding native assembly objects into the planner.
    """

    def load(self, path: Path) -> tuple[PreparedGeometry, tuple[str, ...]]: ...
