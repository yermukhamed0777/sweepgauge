"""K11B: rotationally consistent common volumes and adaptive integration evidence."""

from __future__ import annotations

import math
from pathlib import Path

import pytest
from conftest import base_dict, write_config

from sweepgauge.config import load_config
from sweepgauge.geometry.occt import OcctBackend, available, write_synthetic_step
from sweepgauge.model import RawMeasurement

FIXTURES = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "freecad-1.1.4"
pytestmark = pytest.mark.skipif(not available(), reason="OCCT backend unavailable")

PHI = 0.37
R_ORBIT = 100.0
TIP = 0.1
ANALYTIC_0375 = 0.0039148085116385


def sphere_volume(q: float, phi: float = PHI, radius: float = R_ORBIT, tip: float = TIP) -> float:
    """Closed form, independent of the package's volume helper."""
    sep = 2.0 * radius * math.sin(math.radians(abs(q - phi)) / 2.0)
    if sep > 2.0 * tip:
        return 0.0
    r, s = tip, sep
    return math.pi * (4.0 * r + s) * (2.0 * r - s) ** 2 / 12.0


def raw_at(config_path: Path, q: float) -> RawMeasurement:
    cfg = load_config(config_path)
    return OcctBackend().measure(OcctBackend().prepare(cfg), q, "probe")


@pytest.mark.parametrize(
    "config_path",
    [FIXTURES / "check.yaml", None],
    ids=["freecad-export", "original-ocp-export"],
)
def test_named_benchmark_one_nanocubic_mm(config_path: Path | None, tmp_path: Path) -> None:
    if config_path is None:
        from sweepgauge.examples import generate_example

        generate_example("rotor", tmp_path / "rotor")
        config_path = tmp_path / "rotor" / "check.yaml"
    raw = raw_at(config_path, 0.375)
    assert raw.common_volume_mm3 is not None
    assert abs(raw.common_volume_mm3 - ANALYTIC_0375) <= 1e-9
    assert raw.volume_integration_estimate is not None
    assert math.isfinite(raw.volume_integration_estimate)
    assert raw.volume_integration_estimate <= 1e-6


@pytest.mark.parametrize("q", [0.26, 0.30, 0.32, 0.40, 0.45, 0.48])
@pytest.mark.parametrize("config_path", [FIXTURES / "check.yaml"], ids=["freecad-export"])
def test_partial_overlap_poses_within_window(config_path: Path, q: float) -> None:
    raw = raw_at(config_path, q)
    assert raw.common_volume_mm3 is not None
    assert abs(raw.common_volume_mm3 - sphere_volume(q)) <= 1e-6


def measure_pair(tmp_path: Path, moving: object, fixed: object, *, prismatic: bool = True) -> RawMeasurement:
    tmp_path.mkdir(parents=True, exist_ok=True)
    obj = base_dict()
    obj["moving"]["file"] = "a.step"
    obj["fixed"]["file"] = "b.step"
    if prismatic:
        obj["motion"] = {"kind": "prismatic", "axis": [1, 0, 0], "start_mm": 0, "end_mm": 1}
        obj["sampling"] = {"mode": "uniform", "intervals": 2, "max_evaluations": 10}
    path = write_config(tmp_path, obj)
    write_synthetic_step(tmp_path / "a.step", moving)
    write_synthetic_step(tmp_path / "b.step", fixed)
    return raw_at(path, 0.0)


def test_disjoint_tangent_containment_tiny_cap_and_equal_boxes(tmp_path: Path) -> None:
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeSphere
    from OCP.gp import gp_Pnt

    disjoint = measure_pair(
        tmp_path / "disjoint",
        BRepPrimAPI_MakeSphere(gp_Pnt(0, 0, 0), 0.1).Shape(),
        BRepPrimAPI_MakeSphere(gp_Pnt(1, 0, 0), 0.1).Shape(),
    )
    assert disjoint.common_volume_mm3 == 0.0

    tangent = measure_pair(
        tmp_path / "tangent",
        BRepPrimAPI_MakeSphere(gp_Pnt(0, 0, 0), 0.1).Shape(),
        BRepPrimAPI_MakeSphere(gp_Pnt(0.2, 0, 0), 0.1).Shape(),
    )
    assert tangent.common_volume_mm3 == pytest.approx(0.0, abs=1e-9)

    contained = measure_pair(
        tmp_path / "contained",
        BRepPrimAPI_MakeSphere(gp_Pnt(0, 0, 0), 1.0).Shape(),
        BRepPrimAPI_MakeSphere(gp_Pnt(0, 0, 0), 5.0).Shape(),
    )
    assert contained.common_volume_mm3 == pytest.approx(4 * math.pi / 3, abs=1e-9)

    cap = measure_pair(
        tmp_path / "cap",
        BRepPrimAPI_MakeSphere(gp_Pnt(0, 0, 0), 0.1).Shape(),
        BRepPrimAPI_MakeSphere(gp_Pnt(0.19, 0, 0), 0.1).Shape(),
    )
    assert cap.common_volume_mm3 is not None and 0.0 < cap.common_volume_mm3 < 1e-4

    boxes = measure_pair(
        tmp_path / "boxes",
        BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), 2, 2, 2).Shape(),
        BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), 2, 2, 2).Shape(),
    )
    assert boxes.common_volume_mm3 == pytest.approx(8.0, abs=1e-9)


def test_parameter_axis_orientation_does_not_change_volume(tmp_path: Path) -> None:
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeSphere
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

    def sphere(direction: tuple[float, float, float]) -> object:
        axis = gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(*direction))
        return BRepPrimAPI_MakeSphere(axis, 0.1).Shape()

    plus_x = sphere((1, 0, 0))
    plus_z = sphere((0, 0, 1))
    target = BRepPrimAPI_MakeSphere(gp_Pnt(0.15, 0, 0), 0.1).Shape()
    a = measure_pair(tmp_path / "x", plus_x, target)
    b = measure_pair(tmp_path / "z", plus_z, target)
    assert a.common_volume_mm3 is not None and b.common_volume_mm3 is not None
    assert abs(a.common_volume_mm3 - b.common_volume_mm3) <= 1e-9


def test_integration_target_is_relative_not_the_cutoff(tmp_path: Path) -> None:
    from sweepgauge.geometry import occt

    assert occt.VOLUME_INTEGRATION_EPS_REL == 1e-9
    assert occt.VOLUME_INTEGRATION_EPS_REL < 0.001
    raw = raw_at(FIXTURES / "check.yaml", 0.375)
    assert raw.volume_integration_estimate is not None
    assert raw.volume_integration_estimate <= occt.VOLUME_INTEGRATION_MAX_ESTIMATE
