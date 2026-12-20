"""Shared test fixtures. Pure tests never import OCP."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

from sweepgauge.config import load_config
from sweepgauge.errors import InputError
from sweepgauge.examples import generate_example
from sweepgauge.geometry.protocol import ImportMetadata
from sweepgauge.model import (
    ChecksConfig,
    Config,
    MotionConfig,
    PartRef,
    RawMeasurement,
    SamplingConfig,
)

PY = sys.executable


def make_config(
    tmp_path: Path,
    *,
    mode: str = "adaptive",
    kind: str = "revolute",
    start: float = 0.0,
    end: float = 1.0,
    required_gap: float = 0.05,
    allowance: float = 1e-6,
    band: float = 1e-6,
    volume_tolerance: float = 1e-9,
    max_depth: int = 8,
    max_evaluations: int = 4097,
    min_span: float = 1e-4,
    intervals: int | None = None,
    axis: tuple[float, float, float] = (0.0, 0.0, 1.0),
    origin: tuple[float, float, float] = (0.0, 0.0, 0.0),
) -> Config:
    tmp_path.mkdir(parents=True, exist_ok=True)
    moving = tmp_path / "a.step"
    fixed = tmp_path / "b.step"
    moving.write_bytes(b"dummy")
    fixed.write_bytes(b"dummy")
    unit = "deg" if kind == "revolute" else "mm"
    if mode == "adaptive":
        key = "min_span_deg" if unit == "deg" else "min_span_mm"
        sampling = SamplingConfig(mode, max_depth, max_evaluations, min_span, key.split("_")[-1])
    else:
        sampling = SamplingConfig(mode, 0, max_evaluations, 0.0, unit, intervals or 4)
    from sweepgauge.motion import normalize_axis

    part_a = PartRef(moving, "a", "a.step", "0" * 64)
    part_b = PartRef(fixed, "b", "b.step", "1" * 64)
    motion = MotionConfig(kind, origin, normalize_axis(axis), start, end, unit)
    checks = ChecksConfig(required_gap, allowance, band, volume_tolerance)
    return Config(tmp_path, tmp_path / "check.yaml", "t", "mm", part_a, part_b, motion, sampling, checks)


def make_metadata(ident: str = "a") -> ImportMetadata:
    return ImportMetadata(
        id=ident,
        file=f"{ident}.step",
        sha256="0" * 64,
        normalized_units="mm",
        declared_units=("millimetre",),
        system_length_unit=1.0,
        solid_count=1,
        volume_mm3=1000.0,
        aabb_mm=(-10.0, -10.0, -10.0, 10.0, 10.0, 10.0),
        model_tolerance_mm=None,
        warnings=(),
        transfer_count=1,
        root_count=1,
    )


class AnalyticBackend:
    """Closed-form fixture backend used by planner tests only."""

    name = "analytic"
    version = "1"

    def __init__(self, truth: Any, radius: float | None = None) -> None:
        self.truth = truth
        self.radius = radius

    def prepare(self, config: Config) -> Any:
        from sweepgauge.geometry.protocol import PreparedGeometry

        return PreparedGeometry(
            radius_mm=self.radius, moving=make_metadata("a"), fixed=make_metadata("b"), native=None
        )

    def measure(self, prepared: Any, q: float, pose_id: str) -> RawMeasurement:
        gap, volume, ok = self.truth(q)
        return RawMeasurement(
            pose_id=pose_id,
            q=q,
            distance_mm=gap,
            common_volume_mm3=volume,
            inner_solution=False,
            witness=None,
            query_ok=ok,
            error_code=None if ok else "MOCK_FAILURE",
            reason=None if ok else "injected failure",
            transform=(
                (1.0, 0.0, 0.0, 0.0),
                (0.0, 1.0, 0.0, 0.0),
                (0.0, 0.0, 1.0, 0.0),
                (0.0, 0.0, 0.0, 1.0),
            ),
        )


def slider_truth(q: float) -> tuple[float, float, bool]:
    d = abs(5.0 - q)
    return max(0.0, d - 2.0), 4.0 * max(0.0, 2.0 - d), True


def sphere_truth(
    q: float, radius: float = 100.0, phase: float = 0.37, tip: float = 0.1
) -> tuple[float, float, bool]:
    from math import radians, sin

    sep = 2.0 * radius * sin(radians(abs(q - phase)) / 2.0)
    gap = max(0.0, sep - 2.0 * tip)
    if sep < 2.0 * tip:
        s = sep
        r = tip
        volume = 3.141592653589793 * (4.0 * r + s) * (2.0 * r - s) ** 2 / 12.0
    else:
        volume = 0.0
    return gap, volume, True


@pytest.fixture(scope="session")
def examples(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    root = tmp_path_factory.mktemp("examples")
    out: dict[str, Path] = {}
    for name in ("rotor", "control", "slider", "hinge"):
        try:
            generate_example(name, root / name)
        except InputError as exc:
            pytest.skip(f"example generation unavailable: {exc}")
        out[name] = root / name
    return out


def run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    cmd = [str(PY), "-m", "sweepgauge", *args]
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=240)


def base_dict() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "name": "t",
        "units": "mm",
        "moving": {"id": "a", "file": "a.step"},
        "fixed": {"id": "b", "file": "b.step"},
        "motion": {
            "kind": "revolute",
            "origin_mm": [0, 0, 0],
            "axis": [0, 0, 1],
            "start_deg": 0,
            "end_deg": 1,
        },
        "sampling": {"mode": "adaptive", "max_depth": 8, "max_evaluations": 4097, "min_span_deg": 1e-4},
        "checks": {
            "required_gap_mm": 0.05,
            "numerical_allowance_mm": 1e-6,
            "contact_band_mm": 1e-6,
            "volume_tolerance_mm3": 1e-9,
        },
    }


def write_config(tmp_path: Path, obj: dict[str, Any] | str, *, as_json: bool = False) -> Path:
    tmp_path.mkdir(parents=True, exist_ok=True)
    (tmp_path / "a.step").write_bytes(b"dummy")
    (tmp_path / "b.step").write_bytes(b"dummy")
    path = tmp_path / ("check.json" if as_json else "check.yaml")
    if isinstance(obj, str):
        path.write_text(obj, encoding="utf-8")
    else:
        path.write_text(
            json.dumps(obj) if as_json else yaml.safe_dump(obj, sort_keys=False), encoding="utf-8"
        )
    return path


def load(path: Path) -> Config:
    return load_config(path)
