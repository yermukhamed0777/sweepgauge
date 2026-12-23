"""Advisory RSS metrics are informational and never gate v2 screening."""

from __future__ import annotations

import json
import math
from pathlib import Path

import jsonschema
import pytest
import yaml
from conftest import run_cli

from sweepgauge.assembly import analyze_assembly
from sweepgauge.geometry.occt import available, write_synthetic_step
from sweepgauge.mechanism import load_assembly

pytestmark = pytest.mark.skipif(not available(), reason="OCCT backend unavailable")


def two_boxes(tmp_path: Path, required_gap: float) -> Path:
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt

    write_synthetic_step(tmp_path / "a.step", BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), 1, 1, 1).Shape())
    write_synthetic_step(tmp_path / "b.step", BRepPrimAPI_MakeBox(gp_Pnt(2, 0, 0), 1, 1, 1).Shape())
    manifest = {
        "schema_version": 2,
        "name": "RssFixture",
        "units": "mm",
        "parts": [
            {"id": "A", "file": "a.step", "joint": {"kind": "fixed"}},
            {"id": "B", "file": "b.step", "joint": {"kind": "fixed"}},
        ],
        "sampling": {"max_depth": 8, "max_poses_per_pair": 257},
        "checks": {
            "required_gap_mm": required_gap,
            "numerical_allowance_mm": 1e-6,
            "contact_band_mm": 1e-6,
            "volume_tolerance_mm3": 1e-9,
        },
        "tolerances": {
            "A": {"material_mm": 0.4, "mount_mm": 0, "index_deg": 0},
            "B": {"material_mm": 0.4, "mount_mm": 0, "index_deg": 0},
        },
    }
    path = tmp_path / "check.yaml"
    schema = json.loads((Path(__file__).parents[2] / "schemas/assembly-v2.json").read_text("utf8"))
    jsonschema.Draft202012Validator.check_schema(schema)
    jsonschema.validate(json.loads(json.dumps(manifest)), schema)
    path.write_text(yaml.safe_dump(manifest, sort_keys=False), encoding="utf8")
    return path


def test_v2_rss_never_overrides_worst_case_shortfall(tmp_path: Path) -> None:
    config = two_boxes(tmp_path, 0.3)
    doc = analyze_assembly(load_assembly(config))
    pair = doc["pairs"][0]
    assert doc["status"] == "BUDGET_SHORTFALL" and doc["exit_code"] == 3
    assert pair["status"] == "BUDGET_SHORTFALL" and pair["margin_mm"] is None
    assert pair["advisory_rss_mm"] == pytest.approx(math.sqrt(0.4**2 + 0.4**2))
    assert pair["advisory_rss_mm"] <= pair["budget_mm"] + 1e-12
    assert pair["advisory_rss_margin_mm"] > 0
    assert "informational" in pair["advisory_note"]

    proc = run_cli("assembly", str(config), "--out", str(tmp_path / "report"), "--json")
    assert proc.returncode == 3
    assert json.loads(proc.stdout)["pairs"][0]["advisory_rss_margin_mm"] > 0
