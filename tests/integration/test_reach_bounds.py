"""Conservative reach-bound selection: polyhedral gain, curved-face fallback."""

from __future__ import annotations

import json
import math
from pathlib import Path

import jsonschema
import pytest
import yaml
from conftest import run_cli

from sweepgauge.analysis import analyze
from sweepgauge.assembly import analyze_assembly
from sweepgauge.config import load_config
from sweepgauge.geometry.occt import OcctBackend, _load_part, _occt, available, write_synthetic_step
from sweepgauge.mechanism import load_assembly
from sweepgauge.model import PartRef
from sweepgauge.motion import displacement_bound, rotate_point

pytestmark = pytest.mark.skipif(not available(), reason="OCCT backend unavailable")

ROOT = Path(__file__).resolve().parents[2]


def config(
    tmp_path: Path,
    moving: str,
    fixed: str,
    origin: tuple[float, float, float],
    *,
    axis: tuple[float, float, float] = (0.0, 0.0, 1.0),
    end_deg: float = 1.0,
    required_gap_mm: float = 0.05,
) -> Path:
    document = {
        "schema_version": 1,
        "name": "reach",
        "units": "mm",
        "moving": {"id": "m", "file": moving},
        "fixed": {"id": "f", "file": fixed},
        "motion": {
            "kind": "revolute",
            "origin_mm": list(origin),
            "axis": list(axis),
            "start_deg": 0,
            "end_deg": end_deg,
        },
        "sampling": {"mode": "adaptive", "max_depth": 8, "max_evaluations": 4097, "min_span_deg": 1e-4},
        "checks": {
            "required_gap_mm": required_gap_mm,
            "numerical_allowance_mm": 1e-6,
            "contact_band_mm": 1e-6,
            "volume_tolerance_mm3": 1e-9,
        },
    }
    path = tmp_path / "check.yaml"
    path.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf8")
    return path


def test_polyhedral_parts_opt_into_tighter_radius(tmp_path: Path) -> None:
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt

    write_synthetic_step(tmp_path / "m.step", BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), 10, 10, 1).Shape())
    write_synthetic_step(tmp_path / "f.step", BRepPrimAPI_MakeBox(gp_Pnt(40, 0, 0), 1, 1, 1).Shape())
    api = _occt()
    meta = _load_part(PartRef(tmp_path / "m.step", "m", "m.step", ""), api)[1]
    assert meta.bound_method == "conservative_hull"

    path = config(tmp_path, "m.step", "f.step", (10.0, 0.0, 0.0))
    cfg = load_config(path)
    plain = OcctBackend().prepare(cfg)
    tight = OcctBackend(tight_bounds=True).prepare(cfg)
    assert plain.radius_mm is not None and tight.radius_mm is not None
    assert tight.radius_mm < plain.radius_mm
    assert tight.native["reach_bound_method"] == "conservative_hull"
    assert plain.native["reach_bound_method"] == "aabb_corner"
    # The tighter radius is still >= the true distance of every box vertex.
    assert tight.radius_mm >= 10.0


def test_curved_faces_use_certified_bound_when_tight(tmp_path: Path) -> None:
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Pnt

    write_synthetic_step(tmp_path / "m.step", BRepPrimAPI_MakeCylinder(2, 5).Shape())
    write_synthetic_step(tmp_path / "f.step", BRepPrimAPI_MakeBox(gp_Pnt(40, 0, 0), 1, 1, 1).Shape())
    api = _occt()
    meta = _load_part(PartRef(tmp_path / "m.step", "m", "m.step", ""), api)[1]
    assert meta.bound_method == "aabb_corner"

    cfg = load_config(config(tmp_path, "m.step", "f.step", (10.0, 0.0, 0.0)))
    plain = OcctBackend().prepare(cfg)
    tight = OcctBackend(tight_bounds=True).prepare(cfg)
    assert plain.radius_mm is not None and tight.radius_mm is not None
    assert plain.native["reach_bound_method"] == "aabb_corner"
    assert tight.native["reach_bound_method"] == "curved_certified"
    assert tight.radius_mm < plain.radius_mm
    # The AABB-corner radius is sqrt(12^2 + 2^2), while the cylinder's true
    # maximum axis distance is 10 + 2 = 12 mm.
    assert tight.radius_mm >= 12.0
    assert tight.radius_mm < 12.05
    detail = tight.native["reach_bound_detail"]
    assert detail["method"] == "curved_certified"
    assert detail["fallback"] is None
    assert detail["faces"] == 3
    assert detail["max_face_margin_mm"] > 0.0
    assert math.isfinite(tight.radius_mm)


def test_uncertifiable_curved_profile_falls_back_deterministically(tmp_path: Path, monkeypatch) -> None:
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Pnt

    import sweepgauge.geometry.occt as occt

    write_synthetic_step(tmp_path / "m.step", BRepPrimAPI_MakeCylinder(2, 5).Shape())
    write_synthetic_step(tmp_path / "f.step", BRepPrimAPI_MakeBox(gp_Pnt(40, 0, 0), 1, 1, 1).Shape())
    monkeypatch.setattr(
        occt,
        "curved_reach_profile",
        lambda api, shape: {
            "method": "aabb_fallback",
            "fallback": "no_faces",
            "faces": 0,
            "face_data": (),
        },
    )
    cfg = load_config(config(tmp_path, "m.step", "f.step", (10.0, 0.0, 0.0)))
    plain = OcctBackend().prepare(cfg)
    tight = OcctBackend(tight_bounds=True).prepare(cfg)
    assert tight.native["reach_bound_method"] == "aabb_fallback"
    assert tight.radius_mm == pytest.approx(plain.radius_mm)
    assert tight.native["reach_bound_detail"]["fallback"] == "no_faces"


def test_one_missing_face_invalidates_entire_profile(monkeypatch):
    import sweepgauge.geometry.occt as occt

    original = occt._face_enclosure
    calls = 0

    def fail_second(*args):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise ValueError("missing face certificate")
        return original(*args)

    monkeypatch.setattr(occt, "_face_enclosure", fail_second)
    api = _occt()
    api["BRepBndLib"] = None
    profile = occt.curved_reach_profile(api, _shape_for("cylinder"))
    assert calls == 2 and profile["method"] == "aabb_fallback"
    assert profile["fallback"] == "uncertifiable_faces"


def _mesh_points(shape) -> list[tuple[float, float, float]]:
    from OCP.BRep import BRep_Tool
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS

    BRepMesh_IncrementalMesh(shape, 0.1, False, 0.4, True)
    points: list[tuple[float, float, float]] = []
    explorer = TopExp_Explorer(shape, TopAbs_FACE)
    while explorer.More():
        face = TopoDS.Face(explorer.Current())
        location = TopLoc_Location()
        triangulation = BRep_Tool.Triangulation_s(face, location)
        if triangulation is not None:
            transform = location.Transformation()
            for index in range(1, triangulation.NbNodes() + 1):
                point = triangulation.Node(index).Transformed(transform)
                points.append((point.X(), point.Y(), point.Z()))
        explorer.Next()
    return points


def _axis_distance(
    point: tuple[float, float, float], origin: tuple[float, float, float], axis: tuple[float, float, float]
) -> float:
    delta = (point[0] - origin[0], point[1] - origin[1], point[2] - origin[2])
    projection = sum(delta[i] * axis[i] for i in range(3))
    radial = tuple(delta[i] - projection * axis[i] for i in range(3))
    return math.sqrt(sum(value * value for value in radial))


def _shape_for(kind: str):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.BRepPrimAPI import (
        BRepPrimAPI_MakeBox,
        BRepPrimAPI_MakeCylinder,
        BRepPrimAPI_MakeSphere,
    )
    from OCP.gp import gp_Ax1, gp_Ax2, gp_Dir, gp_Pnt, gp_Trsf

    if kind == "rotated_box":
        shape = BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), 10, 4, 2).Shape()
        rotation = gp_Trsf()
        rotation.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(1, 2, 3)), math.radians(37))
        return BRepBuilderAPI_Transform(shape, rotation, True).Shape()
    if kind == "diagonal_bar":
        shape = BRepPrimAPI_MakeBox(gp_Pnt(0, -0.5, -0.5), 10 * math.sqrt(2), 1, 1).Shape()
        rotation = gp_Trsf()
        rotation.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)), math.radians(45))
        return BRepBuilderAPI_Transform(shape, rotation, True).Shape()
    if kind == "sphere":
        return BRepPrimAPI_MakeSphere(gp_Pnt(1, -2, 3), 2.5).Shape()
    return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(1, -1, 2), gp_Dir(1, 2, 3)), 1.5, 6.0).Shape()


@pytest.mark.parametrize("kind", ["rotated_box", "diagonal_bar", "sphere", "cylinder"])
def test_displacement_bounds_cover_sampled_native_shapes(tmp_path: Path, kind: str) -> None:
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt

    write_synthetic_step(tmp_path / "m.step", _shape_for(kind))
    write_synthetic_step(tmp_path / "f.step", BRepPrimAPI_MakeBox(gp_Pnt(60, 60, 0), 1, 1, 1).Shape())
    cfg = load_config(config(tmp_path, "m.step", "f.step", (4.0, -3.0, 2.0), axis=(1.0, 2.0, 3.0)))
    plain = OcctBackend().prepare(cfg)
    tight = OcctBackend(tight_bounds=True).prepare(cfg)
    assert plain.radius_mm is not None and tight.radius_mm is not None
    if kind in ("rotated_box", "diagonal_bar"):
        assert plain.native["reach_bound_method"] == "aabb_corner"
        assert tight.native["reach_bound_method"] == "conservative_hull"
        assert tight.radius_mm < plain.radius_mm
    else:
        assert plain.native["reach_bound_method"] == "aabb_corner"
        assert tight.native["reach_bound_method"] == "curved_certified"
        assert tight.radius_mm < plain.radius_mm

    points = _mesh_points(tight.native["moving"])
    assert len(points) > 20
    max_axis = max(_axis_distance(point, cfg.motion.origin_mm, cfg.motion.axis) for point in points)
    assert max_axis < tight.radius_mm
    assert max_axis < plain.radius_mm
    for width in (1.0, 17.0, 90.0, 211.0, 359.0):
        actual = max(
            math.dist(
                rotate_point(point, cfg.motion.origin_mm, cfg.motion.axis, 0.0),
                rotate_point(point, cfg.motion.origin_mm, cfg.motion.axis, width / 2.0),
            )
            for point in points
        )
        for radius in (plain.radius_mm, tight.radius_mm):
            bound = displacement_bound(cfg.motion, radius, width)
            assert bound is not None
            assert bound > actual, (kind, width, actual, bound)
            assert bound - actual > 1e-10


def test_diagonal_bar_tight_bounds_increase_screened_margin(tmp_path: Path) -> None:
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt

    write_synthetic_step(tmp_path / "m.step", _shape_for("diagonal_bar"))
    write_synthetic_step(tmp_path / "f.step", BRepPrimAPI_MakeBox(gp_Pnt(30, 0, 0), 1, 1, 1).Shape())
    cfg = load_config(config(tmp_path, "m.step", "f.step", (10.0, 0.0, 0.0), end_deg=20.0))
    plain = analyze(cfg)
    tight = analyze(cfg, tight_bounds=True)
    assert plain.status == tight.status == "SCREENED_UNDER_ASSUMPTIONS"
    assert plain.backend["reach_bound_method"] == "aabb_corner"
    assert tight.backend["reach_bound_method"] == "conservative_hull"
    assert tight.backend["enclosing_radius_mm"] < plain.backend["enclosing_radius_mm"]
    plain_lower = min(leaf.lower_estimate_mm for leaf in plain.leaves if leaf.lower_estimate_mm is not None)
    tight_lower = min(leaf.lower_estimate_mm for leaf in tight.leaves if leaf.lower_estimate_mm is not None)
    assert tight_lower > plain_lower + 0.1
    assert tight_lower - cfg.checks.required_gap_mm > plain_lower - cfg.checks.required_gap_mm + 0.1
    assert tight.counts["evaluations"] <= plain.counts["evaluations"]
    assert tight.to_json_ready()["model_assumptions"]["radius_source"].startswith("tolerance-padded")
    schema = json.loads((ROOT / "schemas/result-v1.json").read_text("utf8"))
    jsonschema.validate(tight.to_json_ready(), schema)


def test_v2_reports_selected_reach_bound_methods(tmp_path: Path) -> None:
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt

    write_synthetic_step(tmp_path / "a.step", BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), 10, 10, 1).Shape())
    write_synthetic_step(tmp_path / "b.step", BRepPrimAPI_MakeBox(gp_Pnt(40, 0, 0), 1, 1, 1).Shape())
    manifest = {
        "schema_version": 2,
        "name": "ReachMethods",
        "units": "mm",
        "parts": [
            {
                "id": "A",
                "file": "a.step",
                "joint": {
                    "kind": "revolute",
                    "origin_mm": [10, 0, 0],
                    "axis": [0, 0, 1],
                    "values_deg": [0, 1],
                },
            },
            {"id": "B", "file": "b.step", "joint": {"kind": "fixed"}},
        ],
        "sampling": {"max_depth": 8, "max_poses_per_pair": 257},
        "checks": {
            "required_gap_mm": 0.05,
            "numerical_allowance_mm": 1e-6,
            "contact_band_mm": 1e-6,
            "volume_tolerance_mm3": 1e-9,
        },
    }
    path = tmp_path / "check.yaml"
    path.write_text(yaml.safe_dump(manifest, sort_keys=False), encoding="utf8")
    model = load_assembly(path)
    plain = analyze_assembly(model)
    tight = analyze_assembly(model, tight_bounds=True)
    assert plain["status"] == tight["status"] == "SCREENED_UNDER_ASSUMPTIONS"
    assert plain["reach_bounds"] == {
        "tight": False,
        "methods": {"A": "aabb_corner", "B": "aabb_corner"},
    }
    assert tight["reach_bounds"]["tight"] is True
    assert tight["reach_bounds"]["methods"]["A"] == "conservative_hull"
    assert plain["pairs"][0]["precision"]["reach_bound_method"] == {
        "A": "aabb_corner",
        "B": "aabb_corner",
    }
    assert tight["pairs"][0]["precision"]["reach_bound_method"]["A"] == "conservative_hull"


def test_cli_check_tight_bounds_planar_gain_and_curved_fallback(tmp_path: Path) -> None:
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Pnt

    planar = tmp_path / "planar"
    planar.mkdir()
    write_synthetic_step(planar / "m.step", _shape_for("diagonal_bar"))
    write_synthetic_step(planar / "f.step", BRepPrimAPI_MakeBox(gp_Pnt(30, 0, 0), 1, 1, 1).Shape())
    cfg = config(planar, "m.step", "f.step", (10.0, 0.0, 0.0), end_deg=20.0)
    plain = run_cli("check", str(cfg), "--out", str(planar / "plain"), "--json")
    tight = run_cli("check", str(cfg), "--out", str(planar / "tight"), "--json", "--tight-bounds")
    assert plain.returncode == tight.returncode == 0, plain.stderr + tight.stderr
    plain_doc = json.loads(plain.stdout)
    tight_doc = json.loads(tight.stdout)
    assert plain_doc["kernel"]["reach_bound_method"] == "aabb_corner"
    assert tight_doc["kernel"]["reach_bound_method"] == "conservative_hull"
    assert tight_doc["kernel"]["enclosing_radius_mm"] < plain_doc["kernel"]["enclosing_radius_mm"]
    assert tight_doc["model_assumptions"]["radius_source"].startswith("tolerance-padded")

    curved = tmp_path / "curved"
    curved.mkdir()
    write_synthetic_step(curved / "m.step", BRepPrimAPI_MakeCylinder(2, 5).Shape())
    write_synthetic_step(curved / "f.step", BRepPrimAPI_MakeBox(gp_Pnt(40, 0, 0), 1, 1, 1).Shape())
    cfg = config(curved, "m.step", "f.step", (10.0, 0.0, 0.0))
    plain = run_cli("check", str(cfg), "--out", str(curved / "plain"), "--json")
    tight = run_cli("check", str(cfg), "--out", str(curved / "tight"), "--json", "--tight-bounds")
    assert plain.returncode == tight.returncode == 0, plain.stderr + tight.stderr
    plain_doc = json.loads(plain.stdout)
    tight_doc = json.loads(tight.stdout)
    assert plain_doc["kernel"]["reach_bound_method"] == "aabb_corner"
    assert tight_doc["kernel"]["reach_bound_method"] == "curved_certified"
    assert tight_doc["kernel"]["enclosing_radius_mm"] < plain_doc["kernel"]["enclosing_radius_mm"]
    assert tight_doc["model_assumptions"]["radius_source"].startswith("tolerance-padded certified")


def test_cli_tolerance_tight_bounds_reduces_enclosing_radius(tmp_path: Path) -> None:
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt

    from sweepgauge import Tolerances, tolerance

    write_synthetic_step(tmp_path / "m.step", _shape_for("diagonal_bar"))
    write_synthetic_step(tmp_path / "f.step", BRepPrimAPI_MakeBox(gp_Pnt(30, 0, 0), 1, 1, 1).Shape())
    cfg = config(tmp_path, "m.step", "f.step", (10.0, 0.0, 0.0), end_deg=20.0)
    common = (
        "tolerance",
        str(cfg),
        "--moving-mm",
        "0.1",
        "--fixed-mm",
        "0.1",
        "--placement-mm",
        "0.1",
        "--json",
    )
    plain = run_cli(*common)
    tight = run_cli(*common, "--tight-bounds")
    assert plain.returncode == tight.returncode == 0, plain.stderr + tight.stderr
    plain_doc = json.loads(plain.stdout)
    tight_doc = json.loads(tight.stdout)
    bounds = Tolerances(0.1, 0.1, 0.1)
    loaded = load_config(cfg)
    baseline = tolerance(loaded, bounds)
    tightened = tolerance(loaded, bounds, tight_bounds=True)
    assert plain_doc["radius_mm"] == pytest.approx(baseline["radius_mm"])
    assert baseline["radius_mm"] == analyze(loaded).backend["enclosing_radius_mm"]
    assert tight_doc["radius_mm"] == pytest.approx(tightened["radius_mm"])
    assert tight_doc["radius_mm"] < plain_doc["radius_mm"]


def test_cli_tolerance_tight_bounds_curved_fallback(tmp_path: Path) -> None:
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Pnt

    write_synthetic_step(tmp_path / "m.step", BRepPrimAPI_MakeCylinder(2, 5).Shape())
    write_synthetic_step(tmp_path / "f.step", BRepPrimAPI_MakeBox(gp_Pnt(40, 0, 0), 1, 1, 1).Shape())
    cfg = config(tmp_path, "m.step", "f.step", (10.0, 0.0, 0.0))
    common = (
        "tolerance",
        str(cfg),
        "--moving-mm",
        "0.1",
        "--fixed-mm",
        "0.1",
        "--placement-mm",
        "0.1",
        "--json",
    )
    plain = run_cli(*common)
    tight = run_cli(*common, "--tight-bounds")
    assert plain.returncode == tight.returncode == 0, plain.stderr + tight.stderr
    plain_doc = json.loads(plain.stdout)
    tight_doc = json.loads(tight.stdout)
    assert tight_doc["radius_mm"] < plain_doc["radius_mm"]
    loaded = load_config(cfg)
    assert tight_doc["radius_mm"] == pytest.approx(
        analyze(loaded, tight_bounds=True).backend["enclosing_radius_mm"]
    )


def test_cli_assembly_tight_bounds_reports_planar_and_curved_methods(tmp_path: Path) -> None:
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

    write_synthetic_step(tmp_path / "a.step", BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), 10, 10, 1).Shape())
    write_synthetic_step(
        tmp_path / "c.step",
        BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(20, 0, 0), gp_Dir(0, 0, 1)), 2, 5).Shape(),
    )
    write_synthetic_step(tmp_path / "b.step", BRepPrimAPI_MakeBox(gp_Pnt(40, 0, 0), 1, 1, 1).Shape())
    manifest = {
        "schema_version": 2,
        "name": "ReachMethodsCli",
        "units": "mm",
        "parts": [
            {
                "id": "A",
                "file": "a.step",
                "joint": {
                    "kind": "revolute",
                    "origin_mm": [10, 0, 0],
                    "axis": [0, 0, 1],
                    "values_deg": [0, 1],
                },
            },
            {"id": "C", "file": "c.step", "joint": {"kind": "fixed"}},
            {"id": "B", "file": "b.step", "joint": {"kind": "fixed"}},
        ],
        "sampling": {"max_depth": 8, "max_poses_per_pair": 257},
        "checks": {
            "required_gap_mm": 0.05,
            "numerical_allowance_mm": 1e-6,
            "contact_band_mm": 1e-6,
            "volume_tolerance_mm3": 1e-9,
        },
    }
    path = tmp_path / "check.yaml"
    path.write_text(yaml.safe_dump(manifest, sort_keys=False), encoding="utf8")
    plain = run_cli("assembly", str(path), "--out", str(tmp_path / "plain"), "--json")
    tight = run_cli("assembly", str(path), "--out", str(tmp_path / "tight"), "--json", "--tight-bounds")
    assert plain.returncode == tight.returncode == 0, plain.stderr + tight.stderr
    plain_doc = json.loads(plain.stdout)
    tight_doc = json.loads(tight.stdout)
    assert plain_doc["reach_bounds"] == {
        "tight": False,
        "methods": {"A": "aabb_corner", "C": "aabb_corner", "B": "aabb_corner"},
    }
    assert tight_doc["reach_bounds"] == {
        "tight": True,
        "methods": {"A": "conservative_hull", "C": "curved_certified", "B": "conservative_hull"},
    }
