import csv
import json
import math
from dataclasses import replace
from itertools import pairwise

import pytest
import yaml
from conftest import run_cli

from sweepgauge import InputError, OutputError, analyze_assembly, load_assembly
from sweepgauge.examples import generate_example


@pytest.fixture(scope="module")
def cell(tmp_path_factory):
    folder = tmp_path_factory.mktemp("transfer")
    generate_example("cell", folder)
    return folder


def test_all_pairs_and_export(cell, tmp_path):
    folder = tmp_path / "critical pose"
    a = load_assembly(cell / "check.yaml")
    doc = analyze_assembly(a, out=folder)
    assert doc["exit_code"] == 1 and doc["pair_count"] == 10 and doc["counts"]["FAIL"] == 1
    assert len({frozenset([p["a"], p["b"]]) for p in doc["pairs"]}) == 10
    pair = next(p for p in doc["pairs"] if p["status"] == "FAIL")
    assert {pair["a"], pair["b"]} == {"Gate", "Tool"}
    assert pair["critical"]["volume_mm3"] == pytest.approx(8)
    assert pair["critical"]["t"] == 0.5
    assert pair["samples"][0]["gap_mm"] == pytest.approx(math.hypot(6, 19))
    assert pair["samples"][-1]["gap_mm"] == pytest.approx(math.hypot(18, 19))
    assert len(list((folder / "pose").glob("*.step"))) == 5
    assert len(list(csv.DictReader((folder / "pairs.csv").read_text().splitlines()))) == 10
    assert "application/json" in (folder / "report.html").read_text(encoding="utf8")
    with pytest.raises(OutputError):
        analyze_assembly(a, out=folder)
    # Reimport all five world-frame exports as a stationary assembly.
    raw = yaml.safe_load((cell / "check.yaml").read_text())
    for item in raw["parts"]:
        item.pop("parent", None)
        item.update(file="pose/part-" + item["id"] + ".step", joint={"kind": "fixed"})
    path = folder / "repeat.json"
    path.write_text(json.dumps(raw))
    repeat = analyze_assembly(load_assembly(path))
    assert repeat["counts"] == doc["counts"]
    assert next(p for p in repeat["pairs"] if p["status"] == "FAIL")["critical"][
        "volume_mm3"
    ] == pytest.approx(8)


def test_cli_revision_and_partitions(cell, tmp_path):
    out = tmp_path / "revision"
    p = run_cli("assembly", str(cell / "revised.yaml"), "--out", str(out), "--json")
    assert p.returncode == 0, p.stdout
    doc = json.loads(p.stdout)
    assert doc == json.loads((out / "result.json").read_text())
    assert doc["counts"]["SCREENED_UNDER_ASSUMPTIONS"] == 10
    for pair in doc["pairs"]:
        leaves = pair["intervals"]
        assert leaves[0]["lo"] == 0 and leaves[-1]["hi"] == 1
        assert all(x["hi"] == y["lo"] for x, y in pairwise(leaves))
        assert all(leaf["lower_mm"] > 0.5 for leaf in leaves)


def test_budget_and_simultaneous_failures(cell):
    a = load_assembly(cell / "check.yaml")
    limited = analyze_assembly(replace(a, max_poses=3))
    assert limited["exit_code"] == 1 and limited["counts"]["UNRESOLVED"] > 0
    revised = load_assembly(cell / "revised.yaml")
    assert analyze_assembly(replace(revised, max_poses=3))["exit_code"] == 3
    same = a.links[0]
    copies = tuple(replace(same, part=replace(same.part, id=k)) for k in ("A", "B", "C"))
    assert analyze_assembly(replace(a, links=copies))["counts"]["FAIL"] == 3
    with pytest.raises(InputError, match="changed"):
        analyze_assembly(
            replace(a, links=(replace(same, part=replace(same.part, digest="bad")), *a.links[1:]))
        )


def test_off_midpoint_overlap_two_moving_parts(cell):
    raw = yaml.safe_load((cell / "check.yaml").read_text())
    raw["parts"] = [
        {
            "id": name,
            "file": "gate.step",
            "joint": {"kind": "prismatic", "axis": [1, 0, 0], "values_mm": values},
        }
        for name, values in (("A", [-5, 15]), ("B", [5, -15]))
    ]
    path = cell / "crossing.json"
    path.write_text(json.dumps(raw))
    doc = analyze_assembly(load_assembly(path))
    pair = doc["pairs"][0]
    assert doc["status"] == "FAIL" and pair["critical"]["t"] == 0.25
    assert pair["critical"]["volume_mm3"] == pytest.approx(64)
    assert all(s["gap_mm"] > 0 for s in pair["samples"] if s["t"] in (0, 0.5, 1))
