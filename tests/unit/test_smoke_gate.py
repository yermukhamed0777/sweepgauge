import runpy
from pathlib import Path

import pytest


def test_rotor_must_fail_even_when_process_returns_success() -> None:
    gate = runpy.run_path(str(Path(__file__).resolve().parents[2] / "scripts/wheel_smoke.py"))
    with pytest.raises(AssertionError):
        gate["require_status"](0, {"result": {"status": "FAIL", "exit_code": 1}}, 1, "FAIL")


def test_doctor_does_not_pass_when_backend_unavailable(monkeypatch, capsys):
    import json

    from sweepgauge import cli
    from sweepgauge.geometry import occt

    monkeypatch.setattr(occt, "available", lambda: False)
    assert cli.main(["doctor", "--json"]) == 2
    assert json.loads(capsys.readouterr().out)["self_test"]["passed"] is False
