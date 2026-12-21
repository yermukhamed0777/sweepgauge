"""Run with the freshly installed interpreter from a separate working directory."""

import importlib.metadata
import json
import os
import subprocess
import sys
from pathlib import Path


def require_status(actual, document, code, status):
    result = document.get("result", document)
    if actual != code or result.get("status") != status or result.get("exit_code", code) != code:
        raise AssertionError((actual, result.get("status"), code, status, document.get("error")))


def main():
    if not __debug__:
        raise RuntimeError("Smoke checks require assertions enabled")
    import yaml

    import sweepgauge

    if not Path(sweepgauge.__file__).resolve().is_relative_to(Path(sys.prefix).resolve()):
        raise RuntimeError("Wrong installation")
    assert importlib.metadata.version("sweepgauge") == sweepgauge.__version__
    fixtures = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "freecad-1.1.4"

    def run(code, status, *args):
        p = subprocess.run(
            [sys.executable, "-I", "-m", "sweepgauge", *args, "--json"],
            capture_output=True,
            timeout=120,
            env={k: v for k, v in os.environ.items() if k != "PYTHONPATH"},
        )
        doc = json.loads(p.stdout)
        require_status(p.returncode, doc, code, status)
        print(args[0], args[-1], code, status)
        return doc

    assert run(0, None, "doctor")["self_test"]["passed"]
    for name in ("rotor", "control", "hinge", "slider", "cell"):
        run(0, "OK", "example", name, "--out", name)
    clevis = fixtures.parents[2] / "benchmarks" / "realworld"
    old = str(clevis / "cylinder_clvis" / "check.yaml")
    new = str(clevis / "cylinder_clvis_fixed" / "check.yaml")
    review = run(
        0,
        "SCREENED_UNDER_ASSUMPTIONS",
        "assembly-compare",
        old,
        new,
        "--reserve-mm",
        "0.002",
        "--out",
        "forward",
    )
    assert review["summary"]["pairs_compared"] == 3
    run(1, "FAIL", "assembly-compare", new, old, "--out", "reverse")
    run(3, "RESERVE_UNPROVEN", "assembly-compare", old, new, "--reserve-mm", "0.01", "--out", "strict")
    run(2, "NOT_COMPARABLE", "assembly-compare", old, "cell/check.yaml", "--out", "other")
    cell = run(1, "FAIL", "assembly", "cell/check.yaml", "--out", "cell-risk")
    assert cell["pair_count"] == 10 and cell["counts"]["FAIL"] == 1
    assert set(cell["representative"]["pair"]) == {"Gate", "Tool"}
    assert cell["representative"]["t"] == 0.5
    revised = run(0, "SCREENED_UNDER_ASSUMPTIONS", "assembly", "cell/revised.yaml", "--out", "cell-clear")
    assert revised["counts"]["SCREENED_UNDER_ASSUMPTIONS"] == 10
    assert len(list(Path("cell-clear/pose").glob("*.step"))) == 5
    resolution = run(
        0,
        "SCREENED_UNDER_ASSUMPTIONS",
        "resolve",
        "cell/toleranced.yaml",
        "--part",
        "Gate",
        "--direction",
        "0",
        "0",
        "1",
        "--step-mm",
        "1",
        "--steps",
        "4",
        "--out",
        "resolved",
    )
    assert resolution["selected"]["moves_mm"] == {"Gate": [0, 0, 4]}
    assert resolution["trials"][3]["status"] == "BUDGET_SHORTFALL"
    assert Path("resolved/solution/evidence/heatmap.csv").stat().st_size > 100
    surface = run(
        1,
        "FAIL",
        "assembly",
        "cell/check.yaml",
        "--surface",
        "Gate",
        "Tool",
        "--level",
        "1",
        "--out",
        "field",
    )
    assert len(surface["surface"]["fields"]["Gate"]["samples"]) == 48
    study = run(
        0,
        "SIMULATION_COMPLETE",
        "simulate",
        "cell/toleranced.yaml",
        "--samples",
        "1",
        "--seed",
        "21",
        "--out",
        "mc",
    )
    assert study["counts"]["FAIL"] == 1
    refined = run(
        0,
        "SCREENED_UNDER_ASSUMPTIONS",
        "refine",
        "cell/revised.yaml",
        "--part",
        "Gate",
        "--direction",
        "0",
        "0",
        "1",
        "--max-mm",
        "4",
        "--precision-mm",
        "0.01",
        "--out",
        "continuous",
    )
    assert refined["selected"]["total_mm"] == 0
    assert "Assembly review" in Path("cell-clear/report.html").read_text(encoding="utf8")
    cfg = yaml.safe_load(Path("control/check.yaml").read_text())
    cfg["sampling"] = {"mode": "uniform", "intervals": 4, "max_evaluations": 8}
    Path("control/uniform.yaml").write_text(yaml.safe_dump(cfg))
    for file, name, code, status in [
        ("rotor/check.yaml", "risk", 1, "FAIL"),
        ("hinge/check.yaml", "arm", 1, "FAIL"),
        ("slider/check.yaml", "slide", 1, "FAIL"),
        ("hinge/revised.yaml", "revision", 0, "SCREENED_UNDER_ASSUMPTIONS"),
        ("control/uniform.yaml", "uniform", 3, "SAMPLED_ONLY"),
        ("slider/threshold.yaml", "threshold", 3, "UNRESOLVED"),
        (fixtures / "check.yaml", "freecad", 1, "FAIL"),
        (fixtures / "control.yaml", "clear", 0, "SCREENED_UNDER_ASSUMPTIONS"),
        (fixtures / "precision.yaml", "invalid", 2, "ERROR"),
    ]:
        data = run(code, status, "check", str(file), "--out", name)
        if code == 2:
            assert data["error"]["code"] == "PRECISION_UNSUPPORTED"
            continue
        assert data == json.loads((Path(name) / "result.json").read_text())
        counts = data["result"]["counts"]
        assert counts["leaves"] == sum(
            counts[k + "_leaves"] for k in ("uniform", "witness", "screened", "unresolved")
        )
        if name in ("risk", "freecad"):
            witness = next(s for s in data["samples"] if s["q"] == 0.375)
            assert abs(witness["common_volume_mm3"] - 0.0039148085116385) < 1e-9
            assert counts["unresolved_leaves"] == 0
    limits = ["slider/clear.yaml", "--moving-mm", "0.4", "--fixed-mm", "0.4", "--placement-mm", "0.3"]
    run(3, "BUDGET_SHORTFALL", "tolerance", *limits)
    relocation = run(
        0,
        "SCREENED_CANDIDATE",
        "optimize",
        *limits,
        "--direction",
        "1",
        "0",
        "0",
        "--steps",
        "3",
        "--step-mm",
        "0.1",
        "--out",
        "relocation",
    )
    assert relocation["selected"]["shift_mm"] == [0.2, 0, 0]
    run(0, "SCREENED_UNDER_ASSUMPTIONS", "check", "relocation/check.json", "--out", "rechecked")
    diff = run(0, "SCREENED_UNDER_ASSUMPTIONS", "compare", "hinge/check.yaml", "hinge/revised.yaml")
    assert diff["baseline"]["status"] == "FAIL" and diff["candidate"]["screened_margin_mm"] > 0
    run(1, "FAIL", "compare", "hinge/revised.yaml", "hinge/check.yaml")
    run(3, "RESERVE_UNPROVEN", "compare", "hinge/check.yaml", "hinge/revised.yaml", "--reserve-mm", "10")
    report = run(
        0,
        "OK",
        "view",
        "rotor/check.yaml",
        "--compare",
        "control/check.yaml",
        "--frames",
        "9",
        "--out",
        "review.html",
    )
    assert report["cases"][0]["overlap_frames"] >= 1
    assert report["cases"][1]["overlap_frames"] == 0
    assert 'id="scene"' in Path("review.html").read_text(encoding="utf8")
    pose = run(0, "OK", "pose", "rotor/check.yaml", "--at", "0.375", "--out", "witness")
    assert pose["reimport_check"]["reproduced"] and pose["finding"]["geometry_state"] == "OVERLAP"


if __name__ == "__main__":
    main()
