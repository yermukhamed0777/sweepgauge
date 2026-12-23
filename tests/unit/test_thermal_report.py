import json
import re
import subprocess
import sys

import pytest

from sweepgauge.cli import main
from sweepgauge.materials import BUILTIN_MATERIALS
from sweepgauge.reporting.thermal_html import render


def test_materials_cli_lazy_deterministic():
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; from sweepgauge.cli import main; "
            "assert main(['materials','list','--json'])==0; "
            "assert 'OCP' not in sys.modules and not any(n.startswith('OCP.') for n in sys.modules)",
        ],
        capture_output=True,
        check=True,
    )
    assert json.loads(proc.stdout) == [BUILTIN_MATERIALS[k].to_dict() for k in sorted(BUILTIN_MATERIALS)]


@pytest.mark.parametrize("category", ["alloy", "polymer", "low_expansion_alloy", "ceramic"])
def test_filter_and_show_materials(category, capsys):
    assert main(["materials", "list", "--category", category, "--json"]) == 0
    specs = json.loads(capsys.readouterr().out)
    assert {s["key"] for s in specs} == {s.key for s in BUILTIN_MATERIALS.values() if s.category == category}
    key = specs[0]["key"]
    assert main(["materials", "show", key, "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == specs[0]
    assert main(["materials", "show", key]) == 0
    assert specs[0]["notes"] in capsys.readouterr().out


def test_materials_cli_errors_and_units(capsys):
    assert main(["materials", "list"]) == 0
    assert "1e-6/K" in capsys.readouterr().out
    assert main(["materials", "show", "unlisted"]) == 2
    assert "unknown material" in capsys.readouterr().err
    assert main(["materials", "list", "--category", "glass", "--json"]) == 2
    assert json.loads(capsys.readouterr().out)["status"] == "ERROR"


@pytest.mark.parametrize("gap", [None, 0.3])
def test_thermal_report_safe_singleton_and_missing_values(gap):
    text = '</script><!-- -->&<b>"'
    row = dict(
        temperature_c=20,
        status="UNRESOLVED",
        min_gap_mm=gap,
        max_overlap_mm3=0,
        worst_case_margin_mm=None,
        critical={"pair": ["a", "b"]},
        critical_pair=text,
        critical_pose_t=0,
    )
    pair = dict(a="a", b="b", nominal_gap_mm=gap, budget_mm=0.02, thermal_allowance_mm=0.01)
    other = dict(pair, a="c", b="d", nominal_gap_mm=1, budget_mm=0.5)
    case = dict(row, pairs=[pair, other], checks={"required_gap_mm": 0.1})
    doc = dict(
        row,
        name=text,
        temperatures=[row],
        reference_temp_c=20,
        temperatures_c=[20],
        critical_temperature_c=20,
        temperature_uncertainty_c=1,
        thermal_warnings=[text],
        materials={},
        couple_joint_mounts=False,
        tool={"version": "test"},
        total_evaluations=3,
    )
    html = render(doc, [case])
    assert html.count("</script>") == 2 and text not in html
    assert "<svg" in html and "'sha256-" in html and "<link" not in html
    assert not re.search(r"<script[^>]*src=|https?://", html)
    data = re.search(r'type="application/json">(.*?)</script>', html)[1]
    assert not set("<>&").intersection(data)
    decoded = json.loads(data)
    assert decoded["name"] == decoded["thermal_warnings"][0] == text
    assert decoded["temperatures"][0]["adjusted_clearance_mm"] == (
        None if gap is None else pytest.approx(0.28)
    )
