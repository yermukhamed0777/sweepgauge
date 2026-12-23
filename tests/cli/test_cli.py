"""Actual subprocess tests: stdout, stderr, exit codes and generated artifacts."""

from __future__ import annotations

import json
from pathlib import Path

from conftest import base_dict, run_cli, write_config


def check(cfg: Path, out: Path) -> tuple[int, dict]:
    p = run_cli("check", str(cfg), "--out", str(out), "--json")
    assert p.stdout.strip(), p.stderr
    return p.returncode, json.loads(p.stdout)


def test_version_help_and_doctor() -> None:
    p = run_cli("--version")
    assert p.returncode == 0 and p.stdout.strip() == "0.2.0"
    p = run_cli("--version", "--json")
    assert json.loads(p.stdout)["version"] == "0.2.0"
    for command in ("doctor", "example", "validate", "check", "pose"):
        h = run_cli(command, "--help")
        assert h.returncode == 0, command
        assert "usage" in h.stdout.lower()
    d = run_cli("doctor", "--json")
    doc = json.loads(d.stdout)
    assert doc["backend"]["version"] == "8.0.1.1.0"
    assert doc["self_test"]["passed"] is True


def test_shutter_example(tmp_path: Path) -> None:
    folder = tmp_path / "installed example"
    result = run_cli("example", "shutter", "--out", str(folder), "--json")
    assert result.returncode == 0, result.stderr
    expected = {
        "StageBase.step",
        "ApertureGuard.step",
        "ShutterShaft.step",
        "ShutterBlade.step",
        "al6061_seizure.yaml",
        "ti64_invar_screened.yaml",
        "README.md",
    }
    assert set(json.loads(result.stdout)["files"]) == {p.name for p in folder.iterdir()} == expected
    assert all((folder / name).stat().st_size for name in expected)
    assert run_cli("example", "shutter", "--out", str(folder)).returncode == 2


def test_example_and_validate(examples: dict[str, Path]) -> None:
    v = run_cli("validate", str(examples["rotor"] / "check.yaml"), "--json")
    assert v.returncode == 0
    doc = json.loads(v.stdout)
    assert doc["inputs"]["moving"]["solid_count"] == 1
    assert doc["sweep_not_run"] is True
    assert doc["config"]["name"] == "rotor"


def test_all_five_statuses(examples: dict[str, Path], tmp_path: Path) -> None:
    rotor_code, rotor = check(examples["rotor"] / "check.yaml", tmp_path / "rotor")
    assert rotor_code == 1 and rotor["result"]["status"] == "FAIL"

    control_code, control = check(examples["control"] / "check.yaml", tmp_path / "control")
    assert control_code == 0 and control["result"]["status"] == "SCREENED_UNDER_ASSUMPTIONS"

    threshold_code, threshold = check(examples["slider"] / "threshold.yaml", tmp_path / "threshold")
    assert threshold_code == 3 and threshold["result"]["status"] == "UNRESOLVED"

    import shutil

    uniform_dir = tmp_path / "uniform"
    uniform_dir.mkdir()
    for name in ("cube.step", "stop.step"):
        shutil.copy(examples["slider"] / name, uniform_dir / name)
    obj = base_dict()
    obj["name"] = "uniform_clear"
    obj["moving"]["file"] = "cube.step"
    obj["fixed"]["file"] = "stop.step"
    obj["motion"] = {"kind": "prismatic", "axis": [1, 0, 0], "start_mm": 0, "end_mm": 2}
    obj["sampling"] = {"mode": "uniform", "intervals": 8, "max_evaluations": 100}
    cfg = write_config(uniform_dir, obj)
    sampled_code, sampled = check(cfg, tmp_path / "sampled")
    assert sampled_code == 3 and sampled["result"]["status"] == "SAMPLED_ONLY"

    bad = run_cli("check", str(tmp_path / "missing.yaml"), "--out", str(tmp_path / "err"), "--json")
    assert bad.returncode == 2
    err = json.loads(bad.stdout)
    assert err["status"] == "ERROR" and err["error"]["code"] == "CONFIG_INVALID"


def test_human_summary_uses_stderr(examples: dict[str, Path], tmp_path: Path) -> None:
    p = run_cli("check", str(examples["control"] / "check.yaml"), "--out", str(tmp_path / "report"))
    assert p.returncode == 0
    assert p.stdout.strip() == ""
    assert "SCREENED" in p.stderr


def test_json_stdout_is_single_document(examples: dict[str, Path], tmp_path: Path) -> None:
    p = run_cli("check", str(examples["rotor"] / "check.yaml"), "--out", str(tmp_path / "r"), "--json")
    text = p.stdout.strip()
    decoder = json.JSONDecoder()
    obj, end = decoder.raw_decode(text)
    assert text[end:].strip() == ""
    assert obj["result"]["status"] == "FAIL"


def test_bad_arguments_are_machine_readable() -> None:
    p = run_cli("check", "--json")
    assert p.returncode == 2
    doc = json.loads(p.stdout)
    assert doc["status"] == "ERROR" and doc["error"]["code"] == "CLI_SYNTAX"


def test_output_collision_refused(examples: dict[str, Path], tmp_path: Path) -> None:
    out = tmp_path / "taken"
    out.mkdir()
    (out / "keep.txt").write_text("do not delete", encoding="utf-8")
    p = run_cli("check", str(examples["control"] / "check.yaml"), "--out", str(out), "--json")
    assert p.returncode == 2
    assert json.loads(p.stdout)["error"]["code"] == "OUTPUT_FAILED"
    assert (out / "keep.txt").read_text(encoding="utf-8") == "do not delete"


def test_pose_export_and_reimport(examples: dict[str, Path], tmp_path: Path) -> None:
    p = run_cli(
        "pose",
        str(examples["rotor"] / "check.yaml"),
        "--at",
        "0.375",
        "--out",
        str(tmp_path / "pose"),
        "--json",
    )
    assert p.returncode == 0, p.stdout
    doc = json.loads(p.stdout)
    assert doc["finding"]["geometry_state"] == "OVERLAP"
    assert doc["reimport_check"]["reproduced"] is True
    assert (tmp_path / "pose" / "moving.step").is_file()
    assert (tmp_path / "pose" / "fixed.step").is_file()
    payload = (
        json.loads((tmp_path / "pose" / "pose.json").read_text(encoding="utf-8"))
        if (tmp_path / "pose" / "pose.json").exists()
        else doc
    )
    assert payload["at"] == 0.375


def test_pose_out_of_range(examples: dict[str, Path], tmp_path: Path) -> None:
    p = run_cli(
        "pose",
        str(examples["rotor"] / "check.yaml"),
        "--at",
        "2",
        "--out",
        str(tmp_path / "badpose"),
        "--json",
    )
    assert p.returncode == 2
    assert json.loads(p.stdout)["error"]["code"] == "POSE_OUT_OF_RANGE"


def test_report_artifacts_and_determinism(examples: dict[str, Path], tmp_path: Path) -> None:
    cfg = examples["control"] / "check.yaml"
    code1, _ = check(cfg, tmp_path / "one")
    code2, _ = check(cfg, tmp_path / "two")
    assert code1 == code2 == 0
    one, two = tmp_path / "one", tmp_path / "two"
    for name in ("result.json", "poses.csv", "intervals.csv", "report.html"):
        assert (one / name).is_file() and (two / name).is_file()
    assert (one / "result.json").read_bytes() == (two / "result.json").read_bytes()
    html_text = (one / "report.html").read_text(encoding="utf-8")
    assert "<svg" in html_text and "required gap" in html_text
    assert "http://" not in html_text and "https://" not in html_text
    assert "cdn" not in html_text.lower()
    poses = (one / "poses.csv").read_text(encoding="utf-8")
    assert poses.startswith("q,q_unit,pose_id")
    intervals = (one / "intervals.csv").read_text(encoding="utf-8")
    assert intervals.startswith("lo,hi,q_unit")


def test_failure_report_keeps_all_evidence(examples: dict[str, Path], tmp_path: Path) -> None:
    code, doc = check(examples["rotor"] / "check.yaml", tmp_path / "fail")
    assert code == 1
    result = doc["result"]
    assert result["counts"]["evaluations"] == len(doc["samples"])
    assert result["extrema"]["first_overlap_q"] == 0.375
    assert result["extrema"]["first_violation_q"] != result["extrema"]["first_overlap_q"]
    assert any(s["geometry_state"] == "OVERLAP" for s in doc["samples"])
    assert sum(1 for _ in doc["interval_leaves"]) == result["counts"]["leaves"]
