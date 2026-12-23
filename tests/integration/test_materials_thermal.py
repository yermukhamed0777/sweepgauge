"""Analytical shutter oracle, native evidence, and thermal CLI contracts."""

import csv
import json
import math
import re
import shutil
from pathlib import Path

import jsonschema
import pytest
import yaml
from conftest import run_cli

from sweepgauge import ThermalAssemblyReport, analyze_thermal_assembly, load_assembly
from sweepgauge.geometry.occt import _load_part, _occt, scale_about_anchor
from sweepgauge.thermal import CSV_COLUMNS

ROOT = Path(__file__).resolve().parents[2]
SHUTTER = ROOT / "benchmarks/materials/insitu_shutter"
AL = "al6061_seizure.yaml"
TI = "ti64_invar_screened.yaml"
SCREENED = "SCREENED_UNDER_ASSUMPTIONS"


def test_installed_shutter_default_cli(tmp_path):
    folder = tmp_path / "shutter"
    example = run_cli("example", "shutter", "--out", str(folder))
    assert example.returncode == 0, example.stderr
    for name, code, gaps in ((AL, 1, [0.18, 0.06495, 0]), (TI, 0, [0.18, 0.138075, 0.09615])):
        manifest = folder / name
        assert manifest.read_text() == (SHUTTER / name).read_text()
        out = tmp_path / manifest.stem
        proc = run_cli("thermal", str(manifest), "--out", str(out), "--json")
        assert proc.returncode == code, proc.stderr
        for ext in ("html", "json", "csv", "md"):
            assert (out / f"thermal.{ext}").stat().st_size > 0
        doc = json.loads((out / "thermal.json").read_text())
        assert doc == json.loads(proc.stdout)
        rows = doc["temperatures"]
        assert [r["temperature_c"] for r in rows] == [20, 95, 170]
        assert [r["min_gap_mm"] for r in rows] == pytest.approx(gaps)
        assert [r["status"] for r in rows] == ([SCREENED, "FAIL", "FAIL"] if code else [SCREENED] * 3)
        if code:
            hot = json.loads((out / rows[-1]["result_path"]).read_text())
            assert hot["critical"]["signed_radial_gap_mm"] == pytest.approx(-0.0501)
            assert rows[-1]["max_overlap_mm3"] > 0


@pytest.mark.parametrize(("name", "alpha", "code"), [(AL, 23.6e-6, 1), (TI, 8.6e-6, 0)])
def test_shutter_sweep_and_signed_radial_oracle(tmp_path, name, alpha, code):
    path = SHUTTER / name
    jsonschema.validate(
        yaml.safe_load(path.read_text()), json.loads((ROOT / "schemas/assembly-v2.json").read_text())
    )
    out = tmp_path / "result"
    report = analyze_thermal_assembly(path, out_dir=out, tight_bounds=True)
    assert isinstance(report, ThermalAssemblyReport)
    assert report.exit_code == code
    assert report.status == ("FAIL" if code else SCREENED)
    assert report["temperatures_c"] == [20, 95, 170]
    assert report["thermal_warnings"] == []
    assert json.loads((out / "thermal.json").read_text()) == report.to_dict()
    assert "Isothermal free expansion" in (out / "thermal.md").read_text()
    html = (out / "thermal.html").read_text(encoding="utf8")
    assert "<svg" in html and not re.search(r"https?://|<link|<script[^>]*src=", html)
    assert ("-0.0501" if code else "0.09615") in html
    data = json.loads(re.search(r'type="application/json">(.*?)</script>', html)[1])
    assert data["min_clearance_mm"] == 0.08 and data["materials"] == report["materials"]
    assert data["temperatures"][-1]["signed_radial_gap_mm"] == (pytest.approx(-0.0501) if code else None)
    with (out / "thermal.csv").open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 3 and tuple(rows[0]) == CSV_COLUMNS
    model = load_assembly(path)
    api = _occt()
    parts = {link.part.id: (link, _load_part(link.part, api)[0]) for link in model.links}
    for row, summary, case in zip(rows, report["temperatures"], report.temperatures, strict=True):
        temp = case["temperature_c"]
        assert float(row["temperature_c"]) == temp
        assert case["pair_count"] == 6 and case["critical_pose_t"] == 0.5
        assert case["critical_pair"] == "ApertureGuard/ShutterBlade"
        assert case["status"] == row["status"] == ("FAIL" if name == AL and temp > 20 else SCREENED)
        detail = json.loads((out / summary["result_path"]).read_text())
        assert detail["status"] == case["status"] and len(detail["pairs"]) == 6
        expected = 65.18 - 65 * (1 + alpha * (temp - 20))
        # The two x-extrema lie on the same radial line at t=1/2. This
        # independent signed check also works when solid distance clamps to 0.
        extrema = []
        for key in ("ApertureGuard", "ShutterBlade"):
            link, solid = parts[key]
            shape = scale_about_anchor(api, solid, link.thermal_anchor_mm, case["scale_factors"][key])
            box = api["Bnd_Box"]()
            api["BRepBndLib"].AddOptimal_s(shape, box, False, False)
            extrema.append((box.GetXMin(), box.GetXMax()))
        assert extrema[0][0] - extrema[1][1] == pytest.approx(expected, abs=1e-3)
        assert case["min_gap_mm"] == pytest.approx(max(0, expected), abs=1e-3)
        assert (case["max_overlap_mm3"] > 0) == (expected < 0)
        assert case["flags"]["overlap"] == (expected < 0)
        if case["status"] == SCREENED:
            assert case["worst_case_margin_mm"] > 0
            assert case["worst_case_margin_mm"] == min(p["margin_mm"] for p in case["pairs"])
        else:
            assert case["worst_case_margin_mm"] < 0
    cli = run_cli("thermal", str(path), "--out", str(tmp_path / "cli"), "--json", "--tight-bounds")
    assert cli.returncode == code, cli.stderr
    assert json.loads(cli.stdout) == report.to_dict()
    assert (tmp_path / "cli/thermal.json").read_bytes() == (out / "thermal.json").read_bytes()
    assert (tmp_path / "cli/thermal.html").read_bytes() == (out / "thermal.html").read_bytes()


def _edit(tmp_path):
    path = shutil.copytree(SHUTTER, tmp_path / "case") / TI
    doc = yaml.safe_load(path.read_text())
    # A stationary pair keeps domain and CLI tests independent of the sweep budget.
    doc["parts"] = doc["parts"][:2]
    return path, doc


@pytest.mark.parametrize(
    ("material", "temp", "reason"), [("invar_36", 260, "Curie"), ("peek_unfilled", 190, "143")]
)
def test_cte_domain_and_explicit_override(tmp_path, material, temp, reason):
    path, doc = _edit(tmp_path)
    doc["parts"][0]["material"] = material
    doc["thermal"]["temperatures_c"] = [temp]
    path.write_text(yaml.safe_dump(doc))
    out = tmp_path / "report"
    args = ("thermal", str(path), "--out", str(out), "--json")
    denied = run_cli(*args)
    assert denied.returncode == 2 and not out.exists()
    assert reason in denied.stdout and "allow_extrapolated_cte" in denied.stdout
    doc["thermal"]["allow_extrapolated_cte"] = True
    path.write_text(yaml.safe_dump(doc))
    permitted = run_cli(*args)
    assert permitted.returncode == 0, permitted.stdout
    result = json.loads(permitted.stdout)
    assert material in result["thermal_warnings"][0]
    assert any("extrapolation" in s and material in s for s in result["assumptions"])
    assert material in (out / "thermal.md").read_text()
    html = (out / "thermal.html").read_text(encoding="utf8")
    assert "CTE extrapolation" in html and reason in html


def test_cli_override_and_temperature_tag_precision(tmp_path):
    path, doc = _edit(tmp_path)
    path.write_text(yaml.safe_dump(doc))
    args = ("thermal", str(path), "--out", str(tmp_path / "run"), "--json", "--temperatures-c")
    for invalid in ("1,,2", "nan", "20,20"):
        assert run_cli(*args, invalid).returncode == 2
    result = run_cli(*args, "-20,20,160,160.000001")
    assert result.returncode == 0, result.stdout
    doc = json.loads(result.stdout)
    assert doc["temperatures_c"] == [-20, 20, 160, 160.000001]
    assert len(list((tmp_path / "run/per_temp").glob("*/result.json"))) == 4


def test_thermal_and_manufacturing_stacks_gate_even_if_rss_passes(tmp_path):
    path, doc = _edit(tmp_path)
    doc["thermal"]["temperatures_c"] = [20]
    doc["tolerances"] = {p["id"]: {"material_mm": 3.5, "mount_mm": 0, "index_deg": 0} for p in doc["parts"]}
    path.write_text(yaml.safe_dump(doc))
    report = analyze_thermal_assembly(path)
    pair = report.temperatures[0]["pairs"][0]
    assert pair["nominal_status"] == SCREENED and pair["status"] == "BUDGET_SHORTFALL"
    assert pair["thermal_allowance_mm"] > 0
    assert pair["budget_mm"] == pytest.approx(7 + pair["thermal_allowance_mm"])
    assert pair["advisory_rss_mm"] == pytest.approx(math.hypot(*(t["mm"] for t in pair["terms"])))
    assert pair["advisory_rss_margin_mm"] > 0
    assert report.status == "FAIL" and report.exit_code == 1


def test_unresolved_thermal_sweep_has_no_positive_reserve(tmp_path):
    path = shutil.copytree(SHUTTER, tmp_path / "case") / TI
    doc = yaml.safe_load(path.read_text())
    doc["sampling"].update(max_depth=0, max_poses_per_pair=3)
    path.write_text(yaml.safe_dump(doc))
    proc = run_cli("thermal", str(path), "--out", str(tmp_path / "limited"), "--json")
    result = json.loads(proc.stdout)
    assert proc.returncode == 3 and result["status"] == "UNRESOLVED"
    assert result["worst_case_margin_mm"] is None
