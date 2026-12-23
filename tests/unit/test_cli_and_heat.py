"""Small pure checks for CLI introspection and renderer colour guards."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

from sweepgauge.cli import _parser, _subcommands, main


def test_registered_subcommands_stay_in_help(capsys: pytest.CaptureFixture[str]) -> None:
    parser = _parser()
    names = _subcommands(parser)
    assert {"assembly", "simulate", "resolve", "refine", "assembly-compare"} <= names
    for name in sorted(names):
        with pytest.raises(SystemExit) as exc:
            parser.parse_args([name, "--help"])
        assert exc.value.code == 0
    assert main(["--help"]) == 0
    output = capsys.readouterr().out
    assert all(name in output for name in names)


def test_tight_bounds_flags_default_false_and_stay_scoped() -> None:
    parser = _parser()
    invocations = [
        ["check", "check.yaml", "--out", "report"],
        [
            "tolerance",
            "check.yaml",
            "--moving-mm",
            "0.1",
            "--fixed-mm",
            "0.1",
            "--placement-mm",
            "0.1",
        ],
        ["assembly", "check.yaml", "--out", "report"],
        ["assembly-compare", "baseline.yaml", "candidate.yaml", "--out", "review"],
    ]
    for argv in invocations:
        assert parser.parse_args(argv).tight_bounds is False
        assert parser.parse_args([*argv, "--tight-bounds"]).tight_bounds is True
    optimize = parser.parse_args(
        [
            "optimize",
            "check.yaml",
            "--moving-mm",
            "0",
            "--fixed-mm",
            "0",
            "--placement-mm",
            "0",
            "--direction",
            "1",
            "0",
            "0",
            "--step-mm",
            "1",
            "--steps",
            "1",
            "--out",
            "study",
        ]
    )
    assert not hasattr(optimize, "tight_bounds")


def test_assembly_arguments_accept_optional_surface() -> None:
    args = _parser().parse_args(["assembly", "check.yaml", "--out", "report"])
    assert args.command == "assembly" and args.surface is None
    assert args.level == 3 and args.jobs == 1 and args.timeout_s is None
    parallel = _parser().parse_args(
        [
            "simulate",
            "check.yaml",
            "--samples",
            "4",
            "--seed",
            "1",
            "--jobs",
            "3",
            "--timeout-s",
            "12.5",
            "--out",
            "x",
        ]
    )
    assert parallel.jobs == 3 and parallel.timeout_s == 12.5
    default = _parser().parse_args(["simulate", "check.yaml", "--samples", "4", "--seed", "1", "--out", "x"])
    assert default.jobs == 1 and default.timeout_s is None
    compare = _parser().parse_args(
        ["assembly-compare", "a.yaml", "b.yaml", "--jobs", "2", "--timeout-s", "5", "--out", "review"]
    )
    assert compare.command == "assembly-compare" and compare.jobs == 2 and compare.timeout_s == 5


def test_heat_color_handles_zero_target_and_bad_numbers() -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    source = Path(__file__).resolve().parents[2] / "src" / "sweepgauge" / "resources" / "assembly.js"
    match = re.search(r"function heatColor\(gap,target,ramp\)\{.*?\n\}", source.read_text("utf8"), re.S)
    assert match is not None
    script = (
        match.group(0)
        + "\n"
        + (
            "const ramp=[[245,61,65],[255,219,95],[50,172,250]];\n"
            "const assert=require('node:assert/strict');\n"
            "assert.deepEqual(heatColor(0,0,ramp),ramp[0]);\n"
            "assert.deepEqual(heatColor(1,0,ramp),ramp[2]);\n"
            "assert.deepEqual(heatColor(NaN,1,ramp),ramp[0]);\n"
            "assert.deepEqual(heatColor(3,1,ramp),ramp[2]);\n"
            "assert.deepEqual(heatColor(0.5,1,ramp),ramp[0].map((v,i)=>v+(ramp[1][i]-v)*0.5));\n"
        )
    )
    completed = subprocess.run([node, "-e", script], capture_output=True, text=True, check=False)
    assert completed.returncode == 0, completed.stderr
