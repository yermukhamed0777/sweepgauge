import runpy
from pathlib import Path

import pytest


def test_rotor_must_fail_even_when_process_returns_success() -> None:
    gate = runpy.run_path(str(Path(__file__).resolve().parents[2] / "scripts/wheel_smoke.py"))
    with pytest.raises(AssertionError):
        gate["require_status"](0, {"result": {"status": "FAIL", "exit_code": 1}}, 1, "FAIL")
