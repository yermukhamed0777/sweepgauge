"""Regression gate for ``assembly-compare`` on the generated TransferCell example."""

from __future__ import annotations

import json
from pathlib import Path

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


def test_regression_is_reported(cell: Path, regressed: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"
    proc = _compare(cell, cell / BASELINE, regressed, out)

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