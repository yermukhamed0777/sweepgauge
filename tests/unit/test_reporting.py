"""Adversarial output tests: no code execution, no stale pass, no silent OCP import."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from conftest import AnalyticBackend, make_config

from sweepgauge.analysis import write_report
from sweepgauge.reporting.csv_report import text_safe
from sweepgauge.reporting.html_report import write_html


def test_text_safe_escapes_formulas_but_not_numbers() -> None:
    assert text_safe("=1+1").startswith("'")
    assert text_safe("@SUM(A1)").startswith("'")
    assert text_safe("-2.5") == "'-2.5"  # text field only
    assert text_safe("normal") == "normal"
    assert text_safe(None) == ""


def test_html_escapes_diagnostic_and_name(tmp_path: Path) -> None:
    cfg = make_config(tmp_path)
    result = __import__("sweepgauge").analyze(cfg, AnalyticBackend(lambda q: (1.0, 0.0, True)))
    result = result.__class__(
        **{
            **result.__dict__,
            "config": cfg.__class__(**{**cfg.__dict__, "name": "<script>alert(1)</script>"}),
        }
    )
    write_html(result, tmp_path / "evil.html")
    text = (tmp_path / "evil.html").read_text(encoding="utf-8")
    assert "<script>alert(1)</script>" not in text
    assert "&lt;script&gt;" in text
    assert "http://" not in text and "https://" not in text


def test_failed_write_removes_staged_directory(tmp_path: Path) -> None:
    import sweepgauge.reporting.html_report as html_report

    cfg = make_config(tmp_path)
    result = __import__("sweepgauge").analyze(cfg, AnalyticBackend(lambda q: (1.0, 0.0, True)))
    original = html_report.write_html

    def boom(*args, **kwargs):  # type: ignore[no-untyped-def]
        raise RuntimeError("disk full")

    html_report.write_html = boom
    try:
        try:
            write_report(result, tmp_path / "staged")
        except RuntimeError:
            pass
        else:
            raise AssertionError("write failure must propagate")
    finally:
        html_report.write_html = original
    assert not (tmp_path / "staged").exists()


def test_public_import_does_not_load_ocp() -> None:
    code = "import sys, sweepgauge; assert 'OCP' not in sys.modules"
    p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr


def test_json_report_rejects_nonfinite(tmp_path: Path) -> None:
    from sweepgauge.reporting.json_report import write_json

    cfg = make_config(tmp_path)
    result = __import__("sweepgauge").analyze(cfg, AnalyticBackend(lambda q: (1.0, 0.0, True)))
    bad = result.__class__(**{**result.__dict__, "counts": {"bad": float("inf")}})
    try:
        write_json(bad, tmp_path / "bad.json")
    except ValueError:
        pass
    else:
        raise AssertionError("nonstandard JSON must be rejected")
    assert not (tmp_path / "bad.json").exists()


def test_csv_numeric_column_keeps_negative(tmp_path: Path) -> None:
    from sweepgauge.reporting.csv_report import num

    assert num(-2.5) == "-2.5"
    assert num(None) == ""
