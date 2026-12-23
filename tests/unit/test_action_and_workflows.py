"""Contracts for the checked-in CI adapter and release permissions."""

import json
import runpy
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
ACTION = ROOT / "scripts/action.py"


def load(name):
    # Preserve the Actions key `on` as a string (PyYAML defaults to YAML 1.1).
    return yaml.load((ROOT / name).read_text(encoding="utf8"), Loader=yaml.BaseLoader)


def test_composite_contract_and_runner_matrix():
    doc = load("action.yml")
    assert doc["inputs"]["manifest"]["required"] == "true"
    defaults = {k: v["default"] for k, v in doc["inputs"].items() if "default" in v}
    assert defaults == {
        "command": "assembly",
        "baseline": "",
        "out": "sweepgauge-report",
        "tight-bounds": "true",
        "reserve-mm": "",
        "python-version": "3.12",
        "package-spec": "sweepgauge==0.2.0",
        "write-summary": "true",
    }
    assert doc["runs"]["using"] == "composite"
    assert set(doc["outputs"]) == {"status", "exit-code", "report-dir"}
    for name, output in doc["outputs"].items():
        assert output["value"] == "${{ steps.gate.outputs." + name + " }}"
    for step in doc["runs"]["steps"]:
        if "run" in step:
            assert step["shell"] == "bash" and "${{" not in step["run"]
    gate = doc["runs"]["steps"][-1]
    assert gate["id"] == "gate" and "scripts/action.py" in gate["run"]
    assert gate["env"]["SG_MANIFEST"] == "${{ inputs.manifest }}"
    ci = load(".github/workflows/ci.yml")
    assert {"push", "pull_request"} <= ci["on"].keys()
    job = ci["jobs"]["action-smoke"]
    assert set(job["strategy"]["matrix"]["os"]) == {"ubuntu-latest", "windows-latest"}
    params = next(step["with"] for step in job["steps"] if step.get("uses") == "./")
    assert params["package-spec"] == "." and (ROOT / params["manifest"]).is_file()


def test_both_archives_and_offline_browsers_are_exercised():
    jobs = load(".github/workflows/ci.yml")["jobs"]
    packaging = "\n".join(s.get("run", "") for s in jobs["packaging"]["steps"])
    assert "scripts/sdist_smoke.py dist/*.tar.gz" in packaging and "scripts/wheel_smoke.py" in packaging
    assert jobs["browsers"]["runs-on"] == "ubuntu-latest"
    browser = "\n".join(s.get("run", "") for s in jobs["browsers"]["steps"])
    assert "playwright install --with-deps chromium webkit" in browser
    assert "for engine in chromium webkit" in browser
    for name in ("assembly", "viewer", "thermal_report", "k14_form"):
        assert f"scripts/test_{name}.cjs" in browser


def test_release_requires_audit_and_opt_in_publishing():
    workflow = load(".github/workflows/release.yml")
    triggers = workflow["on"]
    assert triggers["push"] == {"tags": ["v*"]}
    switch = triggers["workflow_dispatch"]["inputs"]["publish_testpypi"]
    assert switch["type"] == "boolean" and switch["default"] == "false"
    jobs = workflow["jobs"]
    assert workflow["permissions"] == {"contents": "read"}
    steps = jobs["build-and-audit"]["steps"]
    checks = "\n".join(s.get("run", "") for s in steps)
    for check in (
        "-m build",
        "release.py audit dist/",
        "twine check --strict",
        "wheel_smoke.py",
        "sdist_smoke.py",
        "sha256sum",
    ):
        assert check in checks
    assert steps[-1]["uses"].startswith("actions/upload-artifact@")
    for target in ("testpypi", "pypi"):
        job = jobs["publish-" + target]
        assert job["needs"] == "build-and-audit" and job["environment"] == target
        assert job["permissions"]["id-token"] == "write"
        assert job["steps"][0]["uses"].startswith("actions/download-artifact@")
        publish = next(s for s in job["steps"] if s.get("uses") == "pypa/gh-action-pypi-publish@release/v1")
        if target == "testpypi":
            assert "workflow_dispatch" in job["if"] and "inputs.publish_testpypi == true" in job["if"]
            assert publish["with"]["repository-url"] == "https://test.pypi.org/legacy/"
        else:
            assert "startsWith(github.ref, 'refs/tags/v')" in job["if"] and "'push'" in job["if"]
            assert "gh release create" in job["steps"][-1]["run"]
            assert "SHA256SUMS.txt" in job["steps"][-1]["run"]


@pytest.mark.parametrize("command", ["check", "assembly", "assembly-compare", "thermal"])
@pytest.mark.parametrize(
    "verdict,code", [("SCREENED_UNDER_ASSUMPTIONS", 0), ("FAIL", 1), ("ERROR", 2), ("UNRESOLVED", 3)]
)
def test_action_outputs_and_argument_boundaries(tmp_path, monkeypatch, command, verdict, code):
    manifest = "my case; $name.yaml"
    output = tmp_path / "outputs"
    summary = tmp_path / "summary"
    env = dict(
        SG_COMMAND=command,
        SG_MANIFEST=manifest,
        SG_BASELINE="old.yaml",
        SG_OUT=str(tmp_path / "my report"),
        SG_RESERVE="0.01" if command == "assembly-compare" else "",
        SG_TIGHT="true",
        SG_SUMMARY="true",
        GITHUB_OUTPUT=str(output),
        GITHUB_STEP_SUMMARY=str(summary),
    )
    for k, v in env.items():
        monkeypatch.setenv(k, v)

    def invoke(args, *, capture_output):
        assert args[:5] == [sys.executable, "-I", "-m", "sweepgauge", command]
        assert capture_output and "--tight-bounds" in args and args[-1] == manifest
        if command == "assembly-compare":
            assert args[-2] == "old.yaml" and "--reserve-mm=0.01" in args
        result = {"status": verdict, "exit_code": code}
        return subprocess.CompletedProcess(
            args, code, stdout=json.dumps({"result": result} if command == "check" else result)
        )

    monkeypatch.setattr(subprocess, "run", invoke)
    assert runpy.run_path(str(ACTION))["main"]() == code
    assert output.read_text().splitlines() == [
        f"status={verdict}",
        f"exit-code={code}",
        f"report-dir={env['SG_OUT']}",
    ]
    assert verdict in summary.read_text()


def test_action_rejects_missing_baseline_or_invalid_switches():
    args = runpy.run_path(str(ACTION))["arguments"]
    env = dict(
        SG_COMMAND="assembly-compare",
        SG_BASELINE="old",
        SG_MANIFEST="new",
        SG_OUT="evidence",
        SG_TIGHT="false",
        SG_SUMMARY="false",
        SG_RESERVE="",
    )
    assert "--tight-bounds" not in args(env)
    for k, v in [("SG_BASELINE", ""), ("SG_OUT", "a\nb"), ("SG_TIGHT", "maybe"), ("SG_COMMAND", "other")]:
        with pytest.raises(ValueError):
            args(env | {k: v})
