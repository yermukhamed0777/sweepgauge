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
    """Future boundary for XDE assemblies. Not implemented in v1.

    Version 1 deliberately accepts two separate single-solid STEP files in a
    common world frame. Implementations must resolve assembly labels and joint
    transforms explicitly once; this protocol only reserves the seam so the
    planner and reporting layers do not need to change later.
    """

    def load(self, path: Path) -> tuple[PreparedGeometry, tuple[str, ...]]: ...
