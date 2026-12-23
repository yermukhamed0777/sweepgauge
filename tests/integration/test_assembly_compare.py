"""Regression gate for ``assembly-compare`` on the generated TransferCell example."""

from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest
from conftest import run_cli

from sweepgauge.examples import generate_example

BASELINE = "toleranced.yaml"
CHECK = "check.yaml"


@pytest.fixture(scope="module")
def cell(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("transfer")
    generate_example("cell", folder)
    return folder


@pytest.fixture(scope="module")
def same(cell: Path) -> Path:
    """Byte-for-byte copy of the baseline, kept beside it so STEP refs still resolve."""
    path = cell / "same.yaml"
    path.write_bytes((cell / BASELINE).read_bytes())
    return path


@pytest.fixture(scope="module")
def regressed(cell: Path) -> Path:
    """Candidate with the gate parked on the tool (baseline is [6,-6])."""
    text = (cell / BASELINE).read_text(encoding="utf-8")
    assert "values_mm: [6,-6]" in text
    path = cell / "regressed.yaml"
    path.write_text(text.replace("values_mm: [6,-6]", "values_mm: [2,2]"), encoding="utf-8")
    return path


def _compare(cell: Path, baseline: Path, candidate: Path, out: Path, *args: str):
    return run_cli(
        "assembly-compare",
        str(baseline),
        str(candidate),
        "--out",
        str(out),
        *args,
    )


def _pair(payload: dict, a: str, b: str) -> dict:
    for pair in payload["pairs"]:
        if {pair["a"], pair["b"]} == {a, b}:
            return pair
    raise AssertionError(f"pair {a}/{b} not in report")


@pytest.mark.parametrize("invalid", ["nan", "-1", "inf"])
def test_invalid_reserve_has_actionable_error(cell, tmp_path, invalid):
    output = tmp_path / "comparison"
    process = _compare(cell, cell / BASELINE, cell / CHECK, output, "--reserve-mm", invalid, "--json")
    assert process.returncode == 2 and not output.exists()
    error = json.loads(process.stdout)["error"]
    assert error["location"] == "--reserve-mm" and "millimetres" in error["remediation"]


def test_identical_inputs_are_clean(cell: Path, same: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"

    proc = _compare(cell, cell / BASELINE, same, out)

    assert proc.returncode == 0, proc.stderr
    payload = json.loads((out / "comparison.json").read_text(encoding="utf-8"))
    assert payload["identical_inputs"] is True
    assert payload["exit_code"] == 0
    assert payload["summary"]["regressions"] == 0
    assert all(p["classification"] == "NO_CHANGE" for p in payload["pairs"])
    text = (out / "summary.md").read_text(encoding="utf-8")
    assert "Inputs are byte-identical; no changes." in text
    assert "CLEAN" in text
    for name in ("comparison.json", "pairs.csv", "matched.csv", "summary.md", "report.html"):
        assert (out / name).is_file()
    for side in ("baseline", "candidate"):
        evidence = json.loads((out / side / "result.json").read_text(encoding="utf-8"))
        assert evidence["reach_bounds"]["tight"] is False
        assert set(evidence["reach_bounds"]["methods"].values()) == {"aabb_corner"}


def test_tight_bounds_cli_writes_tight_reach_evidence(cell: Path, same: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"

    proc = _compare(cell, cell / BASELINE, same, out, "--tight-bounds")

    assert proc.returncode == 0, proc.stderr
    for side in ("baseline", "candidate"):
        evidence = json.loads((out / side / "result.json").read_text(encoding="utf-8"))
        assert evidence["reach_bounds"]["tight"] is True
        assert set(evidence["reach_bounds"]["methods"].values()) == {"conservative_hull"}


def test_regression_is_reported(cell: Path, regressed: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"
    proc = _compare(cell, cell / BASELINE, regressed, out, "--allow-incomparable")

    assert proc.returncode == 1, proc.stdout
    payload = json.loads((out / "comparison.json").read_text(encoding="utf-8"))
    assert payload["exit_code"] == 1
    assert payload["summary"]["regressions"] == 2

    base_gate = _pair(payload, "Base", "Gate")
    assert base_gate["classification"] == "REGRESSION_GAP_DECREASE"
    assert base_gate["gap_delta_mm"] < 0
    assert base_gate["gap_delta_mm"] == pytest.approx(-0.238, abs=0.02)

    tool_gate = _pair(payload, "Tool", "Gate")
    assert tool_gate["classification"] == "REGRESSION_PERSISTS"
    assert "2 regression(s)" in (proc.stdout + proc.stderr)


def test_reserve_escalates_every_pair(cell: Path, regressed: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"
    proc = _compare(
        cell,
        cell / BASELINE,
        regressed,
        out,
        "--allow-incomparable",
        "--reserve-mm",
        "19",
    )

    assert proc.returncode == 1
    payload = json.loads((out / "comparison.json").read_text(encoding="utf-8"))
    assert payload["summary"]["regressions"] == 10
    reserve = [p for p in payload["pairs"] if p["classification"] == "REGRESSION_RESERVE"]
    assert len(reserve) >= 8
    assert any("below the 19 mm reserve" in reason for p in reserve for reason in p["regression_reasons"])


def test_incomparable_manifests_exit_two(cell: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"
    proc = _compare(cell, cell / CHECK, cell / BASELINE, out)

    assert proc.returncode == 2
    assert "per-part tolerances differ" in (proc.stdout + proc.stderr)
    payload = json.loads((out / "comparison.json").read_text(encoding="utf-8"))
    assert payload["exit_code"] == 2
    assert payload["comparability"]["comparable"] is False


def test_allow_incomparable_still_fails_on_regressions(cell: Path, regressed: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"
    proc = _compare(
        cell,
        cell / CHECK,
        regressed,
        out,
        "--allow-incomparable",
    )

    assert proc.returncode == 1
    payload = json.loads((out / "comparison.json").read_text(encoding="utf-8"))
    assert payload["comparability"]["comparable"] is False
    assert payload["exit_code"] == 1
    assert payload["summary"]["regressions"] >= 2
    assert _pair(payload, "Base", "Gate")["classification"] == "REGRESSION_GAP_DECREASE"


def test_existing_output_directory_is_not_reused(cell: Path, same: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"

    first = _compare(cell, cell / BASELINE, same, out)
    assert first.returncode == 0, first.stderr

    second = _compare(cell, cell / BASELINE, same, out)
    assert second.returncode == 2
    assert "output directory exists and is not empty" in (second.stdout + second.stderr)


def test_identical_manifest_changed_step_and_atomic_output(cell, tmp_path):
    import shutil

    from sweepgauge import ConfigError, OutputError, compare_assemblies

    left = tmp_path / "left"
    right = tmp_path / "right"
    for folder in (left, right):
        shutil.copytree(cell, folder)
    shutil.copyfile(left / "raised.step", left / "gate.step")
    out = tmp_path / "review"
    serial, serial_text, serial_code = compare_assemblies(left / CHECK, right / CHECK)
    doc, text, code = compare_assemblies(left / CHECK, right / CHECK, out, jobs=2, timeout_s=60)
    assert (doc, text, code) == (serial, serial_text, serial_code)
    single_timed = compare_assemblies(left / CHECK, right / CHECK, jobs=1, timeout_s=60)
    assert single_timed == (serial, serial_text, serial_code)
    assert code == 1 and not doc["identical_inputs"] and doc["changed_step_ids"] == ["Gate"]
    assert _pair(doc, "Gate", "Tool")["classification"] == "NEW_OVERLAP"
    assert (out / "baseline/report.html").exists() and (out / "candidate/report.html").exists()
    with pytest.raises(OutputError):
        compare_assemblies(left / CHECK, right / CHECK, out)
    for kwargs in ({"jobs": 0}, {"timeout_s": 0}, {"timeout_s": float("nan")}):
        with pytest.raises(ConfigError):
            compare_assemblies(left / CHECK, right / CHECK, **kwargs)


def test_motion_requires_explicit_opt_in(cell, regressed, tmp_path):
    p = _compare(cell, cell / BASELINE, regressed, tmp_path / "out", "--json")
    assert p.returncode == 2
    assert "Gate joint values differs" in json.loads(p.stdout)["comparability"]["reasons"]


@pytest.mark.parametrize("bad", [-1, float("inf"), float("nan"), True, "1"])
def test_invalid_reserve(bad):
    from sweepgauge import ConfigError, compare_assemblies

    with pytest.raises(ConfigError):
        compare_assemblies("missing", "missing", reserve_mm=bad)


def test_pair_order_and_strict_reserve(tmp_path):
    import shutil

    import yaml

    from sweepgauge import compare_assemblies

    bench = Path(__file__).parents[2] / "benchmarks/realworld"
    old = bench / "cylinder_clvis/check.yaml"
    new = bench / "cylinder_clvis_fixed/check.yaml"
    shuffled = tmp_path / "shuffled"
    shutil.copytree(new.parent, shuffled)
    raw = yaml.safe_load(new.read_text())
    raw["parts"].reverse()
    path = shuffled / "check.yaml"
    path.write_text(json.dumps(raw))
    doc, _, code = compare_assemblies(old, path, reserve_mm=0.002)
    schema = json.loads((Path(__file__).parents[2] / "schemas/assembly-comparison-v2.json").read_bytes())
    jsonschema.validate(json.loads(json.dumps(doc)), schema)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({"command": "assembly-compare"}, schema)
    assert code == 0 and doc["summary"]["pairs_compared"] == 3
    assert _pair(doc, "RodClevis", "Bracket")["classification"] == "IMPROVED"
    strict, _, code = compare_assemblies(old, path, reserve_mm=0.01)
    assert code == 3 and strict["status"] == "RESERVE_UNPROVEN"
    assert min(p["candidate_margin_mm"] for p in strict["pairs"]) == pytest.approx(0.008338, abs=1e-6)
