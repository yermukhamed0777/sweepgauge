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


def test_parallel_assembly_matches_serial(cell):
    from sweepgauge import ConfigError

    model = load_assembly(cell / "check.yaml")
    serial = analyze_assembly(model)
    parallel = analyze_assembly(model, jobs=2)
    assert parallel == serial
    timed = analyze_assembly(model, jobs=2, timeout_s=60)
    assert timed == serial
    single_timed = analyze_assembly(model, jobs=1, timeout_s=60)
    assert single_timed == serial
    for kwargs in ({"jobs": 0}, {"timeout_s": 0}, {"timeout_s": float("nan")}):
        with pytest.raises(ConfigError):
            analyze_assembly(model, **kwargs)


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


def test_stack_search_and_heatmap(cell, tmp_path):
    path = cell / "toleranced.yaml"
    originals = {p: p.read_bytes() for p in cell.iterdir() if p.is_file()}
    out = tmp_path / "design with spaces"
    p = run_cli(
        "resolve",
        str(path),
        "--part",
        "Gate",
        "--direction",
        "0",
        "0",
        "2",
        "--steps",
        "5",
        "--step-mm",
        "1",
        "--out",
        str(out),
        "--json",
    )
    assert p.returncode == 0, p.stdout
    doc = json.loads(p.stdout)
    assert doc == json.loads((out / "search.json").read_bytes())
    assert [v["status"] for v in doc["trials"]] == ["FAIL"] * 3 + [
        "BUDGET_SHORTFALL",
        "SCREENED_UNDER_ASSUMPTIONS",
    ]
    assert doc["selected"]["moves_mm"] == {"Gate": [0, 0, 4]}
    assert doc["selected"]["margin_mm"] > 0
    before = json.loads((out / "before/result.json").read_bytes())
    assert before["counts"]["BUDGET_SHORTFALL"] == 1
    assert before["counts"]["FAIL"] == 1
    rows = list(csv.DictReader((out / "before/heatmap.csv").read_text().splitlines()))
    assert len(rows) == sum(len(x["intervals"]) for x in before["pairs"])
    assert {x["heat"] for x in rows} >= {"FAIL", "BUDGET_SHORTFALL", "SCREENED_UNDER_ASSUMPTIONS"}
    assert all(
        (float(x["margin_mm"]) > 0 if x["heat"] == "SCREENED_UNDER_ASSUMPTIONS" else not x["margin_mm"])
        for x in rows
    )
    after = analyze_assembly(load_assembly(out / "solution/design.json"))
    assert after["counts"]["SCREENED_UNDER_ASSUMPTIONS"] == 10
    assert all(p.read_bytes() == data for p, data in originals.items())


def test_multiple_independent_conflicts_need_both_leaves(cell, tmp_path):
    from sweepgauge import ConfigError, resolve

    raw = yaml.safe_load((cell / "check.yaml").read_text())
    raw["parts"] = [
        dict(id=k, file=file, joint=dict(kind="fixed"))
        for file, ids in [("base.step", "AB"), ("gate.step", "CD")]
        for k in ids
    ]
    path = cell / "two.json"
    path.write_text(json.dumps(raw))

    def search(parts, dest):
        return resolve(path, parts=parts, directions=[(0, 0, 1)], steps=2, step_mm=3, out=dest)

    out = tmp_path / "one"
    failed = search(["B"], out)
    assert failed["exit_code"] == 3 and failed["selected"] is None and not (out / "solution").exists()
    with pytest.raises(OutputError):
        search(["B"], out)
    with pytest.raises(ConfigError):
        search(["Missing"], tmp_path / "bad")
    ok = search(["B", "D"], tmp_path / "both")
    assert ok["selected"]["moves_mm"] == {"B": (0, 0, 3), "D": (0, 0, 3)}
    zero = resolve(
        tmp_path / "both/solution/design.json",
        parts=["B"],
        directions=[(1, 0, 0)],
        steps=1,
        step_mm=1,
        out=tmp_path / "already",
    )
    assert zero["selected"]["total_mm"] == 0 and len(zero["trials"]) == 1


def test_threshold_and_new_collision(cell, tmp_path):
    from sweepgauge import resolve

    raw = yaml.safe_load((cell / "toleranced.yaml").read_text())
    raw["parts"] = [
        dict(id=k, file=f, joint=dict(kind="fixed"))
        for k, f in [("A", "gate.step"), ("B", "gate.step"), ("C", "raised.step")]
    ]
    raw["tolerances"] = {k: dict(material_mm=0.25, mount_mm=0, index_deg=0) for k in "ABC"}
    path = cell / "trap.json"
    path.write_text(json.dumps(raw))
    result = resolve(path, parts=["B"], directions=[(0, 0, 1)], steps=1, step_mm=4, out=tmp_path / "trap")
    assert result["trials"][-1]["blocking"] == [dict(pair=["B", "C"], status="FAIL")]
    raw["parts"].pop()
    del raw["tolerances"]["C"]
    path.write_text(json.dumps(raw))
    border = resolve(path, parts=["B"], directions=[(0, 0, 1)], steps=1, step_mm=3, out=tmp_path / "edge")
    assert border["trials"][-1]["status"] == "UNRESOLVED" and border["exit_code"] == 3


def test_surface_matches_analytic_boxes(cell, tmp_path):
    from sweepgauge import ConfigError

    model = load_assembly(cell / "toleranced.yaml")
    folder = tmp_path / "map"
    doc = analyze_assembly(model, surface=("Gate", "Tool"), level=2, out=folder)
    field = doc["surface"]
    assert field["t"] == 0.5
    for k, lo, hi in [("Gate", (-1, 20, 6), (1, 24, 8)), ("Tool", (0, 20, 6), (4, 28, 8))]:
        mesh = field["fields"][k]
        samples = mesh["samples"]
        assert len(samples) == 192
        # Shared vertices keep triangle indices and per-triangle samples aligned.
        assert len(mesh["t"]) == 3 * len(samples)
        assert all(0 <= index < len(mesh["v"]) // 3 for index in mesh["t"])
        assert len(mesh["v"]) // 3 < 3 * len(samples)
        for pt in samples:
            expected = math.hypot(
                *(max(a - x, 0, x - b) for a, x, b in zip(lo, pt["xyz_mm"], hi, strict=True))
            )
            assert pt["gap_mm"] == pytest.approx(expected, abs=1e-7)
    assert len((folder / "surface.csv").read_text().splitlines()) == 385
    for pair in [("Gate", "Gate"), ("Arm", "Bad")]:
        with pytest.raises(ConfigError):
            analyze_assembly(model, surface=pair)


def test_stochastic_material_reference(cell, tmp_path):
    from sweepgauge import ConfigError, simulate

    raw = yaml.safe_load((cell / "toleranced.yaml").read_text())
    raw["parts"] = [
        dict(id=k, file=f, joint=dict(kind="fixed")) for k, f in [("A", "gate.step"), ("B", "raised.step")]
    ]
    raw["tolerances"] = {k: dict(material_mm=1.5, mount_mm=0, index_deg=0) for k in "AB"}
    raw["sampling"]["max_poses_per_pair"] = 3
    path = cell / "half.json"
    path.write_text(json.dumps(raw))
    model = load_assembly(path)
    doc = simulate(model, samples=64, seed=21, out=tmp_path / "sim")
    for row in doc["trials"]:
        total = sum(e["material_mm"] for e in row["errors"].values())
        assert (row["status"] == "FAIL") == (total > 1.5)
    assert 0.3 < doc["failure_fraction"] < 0.7
    assert doc["pairs"][0]["counts"] == doc["counts"]
    parallel = simulate(model, samples=64, seed=21, out=tmp_path / "sim-par", jobs=2, timeout_s=60)
    assert parallel == doc
    single_timed = simulate(
        model, samples=64, seed=21, out=tmp_path / "sim-single-timed", jobs=1, timeout_s=60
    )
    assert single_timed == doc
    with pytest.raises(ConfigError):
        simulate(model, samples=1, seed=21, out=tmp_path / "sim-bad", timeout_s=-1)
    with pytest.raises(OutputError):
        simulate(model, samples=1, seed=21, out=tmp_path / "sim")


def test_continuous_translation_replay(cell, tmp_path):
    from sweepgauge import ConfigError, refine

    raw = yaml.safe_load((cell / "check.yaml").read_text())
    raw["parts"] = [dict(id=k, file="gate.step", joint=dict(kind="fixed")) for k in "AB"]
    path = cell / "lift.json"
    path.write_text(json.dumps(raw))

    def run(limit, dest):
        return refine(path, part="B", direction=(0, 0, 2), max_mm=limit, precision_mm=0.001, out=dest)

    out = tmp_path / "refined"
    doc = run(4, out)
    lo, hi = doc["bracket_mm"]
    assert lo <= 2.500001 < hi and hi - lo <= 0.001
    assert doc["selected"]["total_mm"] == hi
    assert analyze_assembly(load_assembly(out / "solution/design.json"))["exit_code"] == 0
    fail = run(2, tmp_path / "short")
    assert fail["exit_code"] == 3 and fail["bracket_mm"] is None
    with pytest.raises(ConfigError):
        run(float("nan"), tmp_path / "invalid")
