"""K11A: model precision guard. Durable FreeCAD-exported STEP inputs, no FreeCAD dependency."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest
import yaml
from conftest import run_cli

from sweepgauge.analysis import STATUS_FAIL
from sweepgauge.config import load_config
from sweepgauge.errors import InputError
from sweepgauge.geometry.occt import OcctBackend, available

FIXTURES = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "freecad-1.1.4"
pytestmark = pytest.mark.skipif(not available(), reason="OCCT backend unavailable")


def config_copy(tmp_path: Path, source: str, **checks) -> Path:  # type: ignore[no-untyped-def]
    tmp_path.mkdir(parents=True, exist_ok=True)
    for step in FIXTURES.glob("*.step"):
        target = tmp_path / step.name
        if not target.exists():
            target.write_bytes(step.read_bytes())
    obj = yaml.safe_load((FIXTURES / source).read_text(encoding="utf-8"))
    obj["checks"].update(checks)
    out = tmp_path / source
    out.write_text(yaml.safe_dump(obj, sort_keys=False), encoding="utf-8")
    return out


def test_all_durable_fixtures_present() -> None:
    for name in ("pin.step", "obstacle.step", "clear.step", "check.yaml", "control.yaml", "precision.yaml"):
        assert (FIXTURES / name).is_file(), name


def test_max_topology_tolerance_matches_typed_probe() -> None:
    """ShapeAnalysis and typed BRep_Tool subshape probes must agree on 1e-7 mm."""
    from OCP.BRep import BRep_Tool
    from OCP.ShapeAnalysis import ShapeAnalysis_ShapeTolerance
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_SHAPE, TopAbs_VERTEX
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    backend = OcctBackend()
    cfg = load_config(FIXTURES / "check.yaml")
    prepared = backend.prepare(cfg)
    assert prepared.moving.max_topology_tolerance_mm == pytest.approx(1e-7, abs=1e-12)
    assert prepared.fixed.max_topology_tolerance_mm == pytest.approx(1e-7, abs=1e-12)
    assert prepared.moving.step_uncertainty_mm == pytest.approx(1e-7, abs=1e-12)
    for shape in (prepared.native["moving"], prepared.native["fixed"]):
        sat = float(ShapeAnalysis_ShapeTolerance().Tolerance(shape, 1, TopAbs_SHAPE))
        typed = 0.0
        for kind, cast in (
            (TopAbs_FACE, TopoDS.Face),
            (TopAbs_EDGE, TopoDS.Edge),
            (TopAbs_VERTEX, TopoDS.Vertex),
        ):
            ex = TopExp_Explorer(shape, kind)
            while ex.More():
                typed = max(typed, float(BRep_Tool.Tolerance_s(cast(ex.Current()))))
                ex.Next()
        assert sat == pytest.approx(1e-7, abs=1e-12)
        assert typed == pytest.approx(sat, rel=1e-9)


def test_precision_yaml_is_rejected_in_api_and_cli(tmp_path: Path) -> None:
    cfg = load_config(FIXTURES / "precision.yaml")
    with pytest.raises(InputError) as exc:
        OcctBackend().prepare(cfg)
    diag = exc.value.diagnostic
    assert diag.code == "PRECISION_UNSUPPORTED"
    assert "pin" in json.dumps(diag.to_dict()) and "mm" in diag.message
    p = run_cli("check", str(FIXTURES / "precision.yaml"), "--out", str(tmp_path / "precision"), "--json")
    assert p.returncode == 2
    doc = json.loads(p.stdout)
    assert doc["status"] == "ERROR" and doc["error"]["code"] == "PRECISION_UNSUPPORTED"


def test_neighbor_control_and_rotor_unchanged(tmp_path: Path) -> None:
    control = load_config(FIXTURES / "control.yaml")
    prepared = OcctBackend().prepare(control)
    assert prepared.moving.max_topology_tolerance_mm is not None
    assert math.isfinite(prepared.moving.max_topology_tolerance_mm)
    p = run_cli("check", str(FIXTURES / "control.yaml"), "--out", str(tmp_path / "control"), "--json")
    assert p.returncode == 0
    assert json.loads(p.stdout)["result"]["status"] == "SCREENED_UNDER_ASSUMPTIONS"
    p = run_cli("check", str(FIXTURES / "check.yaml"), "--out", str(tmp_path / "rotor"), "--json")
    assert p.returncode == 1
    assert json.loads(p.stdout)["result"]["status"] == STATUS_FAIL


@pytest.mark.parametrize("bad_value", [0.0, -1e-7, float("nan"), float("inf")])
def test_invalid_or_missing_topology_tolerance_is_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bad_value: float
) -> None:
    from OCP.ShapeAnalysis import ShapeAnalysis_ShapeTolerance

    monkeypatch.setattr(ShapeAnalysis_ShapeTolerance, "Tolerance", lambda *a, **k: bad_value)
    cfg = load_config(FIXTURES / "precision.yaml")
    with pytest.raises(InputError, match="tolerance"):
        OcctBackend().prepare(cfg)


def test_topology_query_exception_is_reported(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from OCP.ShapeAnalysis import ShapeAnalysis_ShapeTolerance

    def boom(*args, **kwargs):  # type: ignore[no-untyped-def]
        raise RuntimeError("native tolerance query failed")

    monkeypatch.setattr(ShapeAnalysis_ShapeTolerance, "Tolerance", boom)
    cfg = load_config(FIXTURES / "control.yaml")
    with pytest.raises(InputError) as exc:
        OcctBackend().prepare(cfg)
    assert "tolerance" in exc.value.message.lower()


def test_each_part_independently(tmp_path: Path) -> None:
    for source in ("check.yaml", "control.yaml"):
        path = config_copy(
            tmp_path / source,
            source,
            numerical_allowance_mm=1e-12,
            contact_band_mm=1e-12,
        )
        with pytest.raises(InputError) as exc:
            OcctBackend().prepare(load_config(path))
        assert "pin" in json.dumps(exc.value.diagnostic.to_dict())


def test_equality_at_documented_boundary_is_accepted(tmp_path: Path) -> None:
    floor = 2e-7  # 1e-7 per part, summed as the conservative documented policy
    path = config_copy(
        tmp_path,
        "control.yaml",
        numerical_allowance_mm=floor,
        contact_band_mm=floor,
    )
    prepared = OcctBackend().prepare(load_config(path))
    assert prepared.moving.max_topology_tolerance_mm is not None
    p = run_cli("check", str(path), "--out", str(tmp_path / "boundary"), "--json")
    assert p.returncode == 0
    doc = json.loads(p.stdout)
    assert doc["inputs"]["moving"]["max_topology_tolerance_mm"] == pytest.approx(1e-7, abs=1e-12)
    assert doc["inputs"]["moving"]["step_uncertainty_mm"] == pytest.approx(1e-7, abs=1e-12)


def test_pose_export_enforces_precision(tmp_path: Path) -> None:
    p = run_cli(
        "pose",
        str(FIXTURES / "precision.yaml"),
        "--at",
        "0.375",
        "--out",
        str(tmp_path / "pose"),
        "--json",
    )
    assert p.returncode == 2
    assert json.loads(p.stdout)["error"]["code"] == "PRECISION_UNSUPPORTED"


def test_validate_enforces_precision(tmp_path: Path) -> None:
    p = run_cli("validate", str(FIXTURES / "precision.yaml"), "--json")
    assert p.returncode == 2
    assert json.loads(p.stdout)["error"]["code"] == "PRECISION_UNSUPPORTED"
