"""Real STEP/B-rep integration tests. Skipped only when the backend is absent."""

from __future__ import annotations

import math
from pathlib import Path

import pytest
from conftest import base_dict, write_config

from sweepgauge.analysis import analyze
from sweepgauge.config import load_config
from sweepgauge.errors import InputError
from sweepgauge.geometry.occt import OcctBackend, available, write_synthetic_step
from sweepgauge.model import RawMeasurement, classify_measurement
from sweepgauge.motion import normalize_axis, rotate_point

pytestmark = pytest.mark.skipif(not available(), reason="OCCT backend unavailable")


def prep(config_path: Path):  # type: ignore[no-untyped-def]
    cfg = load_config(config_path)
    return cfg, OcctBackend().prepare(cfg)


def measured(backend: OcctBackend, prepared, q: float, checks):  # type: ignore[no-untyped-def]
    return classify_measurement(backend.measure(prepared, q, f"p{q}"), checks)


def config_for(tmp_path: Path, moving: str, fixed: str, **motion) -> Path:  # type: ignore[no-untyped-def]
    obj = base_dict()
    obj["moving"]["file"] = moving
    obj["fixed"]["file"] = fixed
    if motion.get("kind") == "prismatic":
        obj["motion"] = dict(motion)
        obj["sampling"] = {"mode": "adaptive", "max_depth": 8, "max_evaluations": 4097, "min_span_mm": 1e-4}
    else:
        obj["motion"].update(motion)
    return write_config(tmp_path, obj)


def test_step_box_round_trip_volume_six(tmp_path: Path) -> None:
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox

    write_synthetic_step(tmp_path / "box.step", BRepPrimAPI_MakeBox(1, 2, 3).Shape())
    path = config_for(tmp_path, "box.step", "box.step")
    cfg, prepared = prep(path)
    assert abs(prepared.moving.volume_mm3 - 6.0) < 1e-9
    assert prepared.moving.solid_count == 1
    assert prepared.moving.declared_units == ("millimetre",)
    assert prepared.moving.system_length_unit == 1.0
    assert cfg.name == "t"


def test_slider_seven_numerical_truths(examples: dict[str, Path]) -> None:
    cfg, prepared = prep(examples["slider"] / "check.yaml")
    backend = OcctBackend()
    expected_gaps = [3, 0.25, 0, 0, 0, 0, 1]
    expected_volumes = [0, 0, 0, 1, 8, 0, 0]
    for q, eg, ev in zip([0, 2.75, 3, 3.25, 5, 7, 8], expected_gaps, expected_volumes, strict=False):
        m = measured(backend, prepared, q, cfg.checks)
        assert abs(m.raw_distance_mm - eg) < 1e-6, (q, m.raw_distance_mm)
        assert abs(m.common_volume_mm3 - ev) < 1e-6, (q, m.common_volume_mm3)


def test_aabb_overlap_alone_is_not_collision(tmp_path: Path) -> None:
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeSphere
    from OCP.gp import gp_Pnt

    write_synthetic_step(tmp_path / "s1.step", BRepPrimAPI_MakeSphere(gp_Pnt(0, 0, 0), 0.1).Shape())
    write_synthetic_step(tmp_path / "s2.step", BRepPrimAPI_MakeSphere(gp_Pnt(0.15, 0.15, 0.15), 0.1).Shape())
    path = config_for(tmp_path, "s1.step", "s2.step", kind="prismatic", axis=[1, 0, 0], start_mm=0, end_mm=1)
    cfg, prepared = prep(path)
    m = measured(OcctBackend(), prepared, 0.0, cfg.checks)
    a, b = prepared.moving.aabb_mm, prepared.fixed.aabb_mm
    assert all(a[i] <= b[i + 3] and b[i] <= a[i + 3] for i in range(3))  # AABBs overlap
    assert m.raw_distance_mm is not None and m.raw_distance_mm > 0.05
    assert m.common_volume_mm3 == 0.0
    assert m.geometry_state == "SEPARATED"


def test_sphere_gaps_and_partial_volume(examples: dict[str, Path]) -> None:
    cfg, prepared = prep(examples["rotor"] / "check.yaml")
    backend = OcctBackend()
    for q, expected in ((0.0, 0.44577070115), (1.0, 0.89955188962), (0.5, 0.02689275426)):
        m = measured(backend, prepared, q, cfg.checks)
        assert abs(m.raw_distance_mm - expected) < 1e-6
    m = measured(backend, prepared, 0.375, cfg.checks)
    assert m.geometry_state == "OVERLAP"
    assert abs(m.common_volume_mm3 - 0.00391485706) < 1e-6


def test_containment_and_inner_solution(tmp_path: Path) -> None:
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeSphere
    from OCP.gp import gp_Pnt

    write_synthetic_step(tmp_path / "inner.step", BRepPrimAPI_MakeSphere(gp_Pnt(0, 0, 0), 1).Shape())
    write_synthetic_step(tmp_path / "outer.step", BRepPrimAPI_MakeSphere(gp_Pnt(0, 0, 0), 5).Shape())
    cfg, prepared = prep(config_for(tmp_path, "inner.step", "outer.step"))
    m = measured(OcctBackend(), prepared, 0.0, cfg.checks)
    assert m.raw_distance_mm == 0.0
    assert m.inner_solution is True
    assert abs(m.common_volume_mm3 - 4 * math.pi / 3) < 1e-6
    assert m.geometry_state == "OVERLAP"


def test_witness_points_match_scalar_distance(examples: dict[str, Path]) -> None:
    cfg, prepared = prep(examples["rotor"] / "check.yaml")
    m = measured(OcctBackend(), prepared, 0.0, cfg.checks)
    assert m.witness is not None and m.witness.moving and m.witness.fixed
    sep = math.dist(m.witness.moving, m.witness.fixed)
    assert abs(sep - m.raw_distance_mm) < max(1e-6, m.raw_distance_mm * 1e-6)


def test_non_mm_unit_is_rejected_without_scaling(tmp_path: Path) -> None:
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox

    write_synthetic_step(tmp_path / "metre.step", BRepPrimAPI_MakeBox(1, 2, 3).Shape())
    text = (tmp_path / "metre.step").read_text(encoding="utf-8")
    (tmp_path / "metre.step").write_text(
        text.replace("SI_UNIT(.MILLI.,.METRE.)", "SI_UNIT($,.METRE.)"), encoding="utf-8"
    )
    path = config_for(tmp_path, "metre.step", "metre.step")
    with pytest.raises(InputError, match="millimetre"):
        OcctBackend().prepare(load_config(path))


def test_multi_solid_step_is_rejected(tmp_path: Path) -> None:
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt

    a = BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), 1, 1, 1).Shape()
    b = BRepPrimAPI_MakeBox(gp_Pnt(5, 0, 0), 1, 1, 1).Shape()
    write_synthetic_step(tmp_path / "two.step", BRepAlgoAPI_Fuse(a, b).Shape())
    path = config_for(tmp_path, "two.step", "two.step")
    with pytest.raises(InputError, match="one solid"):
        OcctBackend().prepare(load_config(path))


def test_face_only_step_is_rejected(tmp_path: Path) -> None:
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer

    ex = TopExp_Explorer(BRepPrimAPI_MakeBox(1, 1, 1).Shape(), TopAbs_FACE)
    write_synthetic_step(tmp_path / "face.step", ex.Current())
    path = config_for(tmp_path, "face.step", "face.step")
    with pytest.raises(InputError, match="no solid"):
        OcctBackend().prepare(load_config(path))


def test_truncated_step_is_rejected(tmp_path: Path) -> None:
    (tmp_path / "bad.step").write_text("ISO-10303-21;\nHEADER; garbage", encoding="utf-8")
    path = config_for(tmp_path, "bad.step", "bad.step")
    with pytest.raises(InputError):
        OcctBackend().prepare(load_config(path))


def test_embedded_placement_honored_once(tmp_path: Path) -> None:
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt

    write_synthetic_step(tmp_path / "placed.step", BRepPrimAPI_MakeBox(gp_Pnt(10, 20, 30), 2, 2, 2).Shape())
    write_synthetic_step(tmp_path / "fixed.step", BRepPrimAPI_MakeBox(gp_Pnt(20, 20, 30), 2, 2, 2).Shape())
    obj = base_dict()
    obj["moving"]["file"] = "placed.step"
    obj["fixed"]["file"] = "fixed.step"
    obj["motion"] = {"kind": "prismatic", "axis": [1, 0, 0], "start_mm": 0, "end_mm": 5}
    obj["sampling"] = {"mode": "uniform", "intervals": 2, "max_evaluations": 10}
    path = write_config(tmp_path, obj)
    cfg, prepared = prep(path)
    assert prepared.moving.aabb_mm[0] == pytest.approx(10.0, abs=1e-6)
    m = measured(OcctBackend(), prepared, 5.0, cfg.checks)
    assert abs(m.raw_distance_mm - 3.0) < 1e-6  # [10,12] + 5 -> [15,17], gap to [20,22] = 3


def test_occt_transform_matches_pure_math() -> None:
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf

    origin = (10.0, 2.0, 0.0)
    u = normalize_axis((1.0, 2.0, 3.0))
    q = 47.0
    t = gp_Trsf()
    t.SetRotation(gp_Ax1(gp_Pnt(*origin), gp_Dir(*u)), math.radians(q))
    p = (11.0, 5.0, -2.0)
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex

    native = BRepBuilderAPI_Transform(BRepBuilderAPI_MakeVertex(gp_Pnt(*p)).Shape(), t, True).Shape()
    vertex = __import__("OCP.TopAbs", fromlist=["TopAbs_VERTEX"]).TopAbs_VERTEX
    from OCP.BRep import BRep_Tool
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    ex = TopExp_Explorer(native, vertex)
    point = BRep_Tool.Pnt_s(TopoDS.Vertex(ex.Current()))
    expected = rotate_point(p, origin, u, q)
    assert math.dist((point.X(), point.Y(), point.Z()), expected) < 1e-6


def test_injected_failed_measurement_is_visible(examples: dict[str, Path]) -> None:
    cfg = load_config(examples["control"] / "check.yaml")
    base = OcctBackend()
    prepared = base.prepare(cfg)

    class Injected:
        name = "injected"
        version = "1"

        def prepare(self, config):  # type: ignore[no-untyped-def]
            return prepared

        def measure(self, prep, q, pose_id):  # type: ignore[no-untyped-def]
            if abs(q - 0.5) < 1e-12:
                return RawMeasurement(
                    pose_id,
                    q,
                    None,
                    None,
                    None,
                    None,
                    False,
                    "INJECTED_FAILURE",
                    "injected",
                    ((1.0, 0, 0, 0), (0, 1.0, 0, 0), (0, 0, 1.0, 0), (0, 0, 0, 1.0)),
                )
            return base.measure(prep, q, pose_id)

    res = analyze(cfg, Injected())
    assert res.status != "SCREENED_UNDER_ASSUMPTIONS"
    assert any(d.code == "INJECTED_FAILURE" for d in res.diagnostics)


def test_injected_contradiction_is_visible(examples: dict[str, Path]) -> None:
    cfg = load_config(examples["control"] / "check.yaml")
    base = OcctBackend()
    prepared = base.prepare(cfg)

    class Injected:
        name = "injected"
        version = "1"

        def prepare(self, config):  # type: ignore[no-untyped-def]
            return prepared

        def measure(self, prep, q, pose_id):  # type: ignore[no-untyped-def]
            if abs(q - 0.5) < 1e-12:
                return RawMeasurement(
                    pose_id,
                    q,
                    0.5,
                    1e-5,
                    False,
                    None,
                    True,
                    None,
                    None,
                    ((1.0, 0, 0, 0), (0, 1.0, 0, 0), (0, 0, 1.0, 0), (0, 0, 0, 1.0)),
                )
            return base.measure(prep, q, pose_id)

    res = analyze(cfg, Injected())
    assert res.status != "SCREENED_UNDER_ASSUMPTIONS"
    assert any(d.code == "CONTRADICTORY_EVIDENCE" for d in res.diagnostics)
