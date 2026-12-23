import json
import math
from dataclasses import replace

import pytest
from conftest import run_cli

from sweepgauge import InputError, OutputError, Tolerances, analyze, load_config, optimize, tolerance
from sweepgauge import manufacturing as m

ZERO = Tolerances(0, 0, 0)
STACK = Tolerances(0.4, 0.4, 0.3)


def slider(examples):
    return load_config(examples["slider"] / "clear.yaml")


def test_slider_envelope_and_equality(examples):
    cfg = slider(examples)
    for stack in (ZERO, Tolerances(0.1, 0.2, 0.3)):
        r = tolerance(cfg, stack)
        assert r["exit_code"] == 0
        assert r["nominal"]["min_sampled_gap_mm"] == pytest.approx(1)
        assert r["remaining_margin_mm"] == pytest.approx(1 - 1e-6 - r["screening_target_mm"])
    equal = tolerance(cfg, Tolerances(0.95, 0, 0))
    assert equal["exit_code"] == 3 and equal["remaining_margin_mm"] is None
    short = tolerance(cfg, STACK)
    assert short["status"] == "BUDGET_SHORTFALL" and short["exit_code"] == 3
    assert short["screening_target_mm"] == pytest.approx(1.15)
    assert cfg.checks.required_gap_mm == 0.05
    with pytest.raises(InputError):
        tolerance(cfg, Tolerances(0, 0, 0, 1))


def test_advisory_rss_cannot_screen_shortfall(examples):
    result = tolerance(slider(examples), STACK)
    assert result["status"] == "BUDGET_SHORTFALL" and result["exit_code"] == 3
    assert result["remaining_margin_mm"] is None
    assert result["contributions_mm"]["advisory_rss_mm"] == pytest.approx(math.sqrt(0.41))
    assert result["advisory_rss_mm"] == pytest.approx(math.sqrt(0.41))
    assert result["advisory_rss_margin_mm"] > 0


def test_search_grid_and_reproduction(examples, tmp_path):
    cfg = slider(examples)
    out = tmp_path / "trial spaces"
    result = optimize(cfg, STACK, directions=[(-1, 0, 0), (2, 0, 0)], step_mm=0.1, steps=4, out=out)
    assert len(result["trials"]) == 5
    assert result["selected"]["shift_mm"] == [0.2, 0, 0]
    # Independent box calculation. x=3 minus 2 mm stroke plus 0.2 mm shift.
    assert result["selected"]["remaining_margin_mm"] == pytest.approx(1.2 - 1.15 - 1e-6)
    assert analyze(load_config(out / "check.json")).exit_code == 0
    assert load_config(out / "design.json").checks == cfg.checks
    assert (out / "moving.step").read_bytes() == cfg.moving.path.read_bytes()
    assert (out / "fixed.step").read_bytes() != cfg.fixed.path.read_bytes()
    assert json.loads((out / "search.json").read_text())["selected"] == result["selected"]
    assert "evidence/report.html" in (out / "search.html").read_text(encoding="utf8")
    assert (out / "evidence/report.html").exists()
    with pytest.raises(OutputError):
        optimize(cfg, ZERO, directions=[(1, 0, 0)], step_mm=0.1, steps=2, out=out)


def test_same_distance_prefers_stronger_margin(examples, tmp_path):
    result = optimize(
        slider(examples), STACK, directions=[(1, 1, 0), (1, 0, 0)], step_mm=0.3, steps=1, out=tmp_path / "tie"
    )
    _, diagonal, straight = result["trials"]
    assert diagonal["remaining_margin_mm"] == pytest.approx(0.3 / 2**0.5 - 0.15 - 1e-6)
    assert straight["remaining_margin_mm"] == pytest.approx(0.15 - 1e-6)
    assert result["selected"]["shift_mm"] == [0.3, 0, 0]


def test_non_cardinal_axis(examples, tmp_path):
    import yaml

    cfg = slider(examples)
    raw = yaml.safe_load(cfg.config_file.read_text())
    raw["motion"]["axis"] = [1, 1, 0]
    for part in (cfg.moving, cfg.fixed):
        (tmp_path / part.file).write_bytes(part.path.read_bytes())
    path = tmp_path / "diagonal.json"
    path.write_text(json.dumps(raw))
    source = load_config(path)
    optimize(source, ZERO, directions=[(1, 0, 0)], step_mm=0.1, steps=1, out=tmp_path / "diag")
    assert load_config(tmp_path / "diag/design.json").motion == source.motion


def test_short_grid_and_zero_shift(examples, tmp_path):
    cfg = slider(examples)
    args = {"directions": [(1, 0, 0)], "step_mm": 0.1, "steps": 1}
    fail = optimize(cfg, STACK, out=tmp_path / "fail", **args)
    assert fail["selected"] is None and fail["exit_code"] == 3
    assert {p.name for p in (tmp_path / "fail").iterdir()} == {"search.json", "search.html"}
    good = optimize(cfg, ZERO, out=tmp_path / "zero", **args)
    assert good["selected"]["distance_mm"] == 0 and len(good["trials"]) == 1
    assert (tmp_path / "zero/fixed.step").read_bytes() == cfg.fixed.path.read_bytes()


def test_hinge_indexing_and_tolerance_shortfall(examples, tmp_path):
    cfg = load_config(examples["hinge"] / "check.yaml")
    bounds = Tolerances(0.15, 0.1, 0.25, 0.2)
    result = optimize(cfg, bounds, directions=[(0, 1, 0)], step_mm=1, steps=14, out=tmp_path / "hinge")
    assert result["original"]["exit_code"] == 1
    assert result["trials"][12]["status"] == "BUDGET_SHORTFALL"
    assert result["selected"]["shift_mm"] == [0, 13, 0]
    assert result["selected"]["screening_target_mm"] == pytest.approx(1.13967, abs=1e-5)
    assert result["selected"]["remaining_margin_mm"] > 0


def test_untrusted_and_stale(examples, tmp_path, monkeypatch):
    cfg = slider(examples)
    with pytest.raises(InputError, match="changed"):
        tolerance(replace(cfg, fixed=replace(cfg.fixed, digest="0" * 64)), ZERO)
    uniform = replace(cfg, sampling=replace(cfg.sampling, mode="uniform", intervals=4))
    assert tolerance(uniform, ZERO)["exit_code"] == 3
    for case, steps, step in (
        (uniform, 2, 0.1),
        (cfg, 129, 0.1),
        (cfg, 0, 0.1),
        (cfg, 1, 0),
        (cfg, 1, float("inf")),
    ):
        with pytest.raises(InputError):
            optimize(case, ZERO, directions=[(1, 0, 0)], step_mm=step, steps=steps, out=tmp_path / "bad")
    # Simulate a writer that silently ignores the requested translation.
    monkeypatch.setattr(m, "export_fixed_shift", lambda *args: None)
    with pytest.raises(InputError, match="reproduce"):
        optimize(cfg, STACK, directions=[(1, 0, 0)], step_mm=0.1, steps=2, out=tmp_path / "bad")
    assert not (tmp_path / "bad").exists()


def test_cli_envelope(examples, tmp_path):
    args = [
        str(examples["slider"] / "clear.yaml"),
        "--moving-mm",
        ".4",
        "--fixed-mm",
        ".4",
        "--placement-mm",
        ".3",
    ]
    p = run_cli("tolerance", *args, "--json")
    assert p.returncode == 3 and json.loads(p.stdout)["status"] == "BUDGET_SHORTFALL"
    p = run_cli(
        "optimize",
        *args,
        "--direction",
        "1",
        "0",
        "0",
        "--steps",
        "2",
        "--step-mm",
        ".1",
        "--out",
        str(tmp_path / "ok"),
        "--json",
    )
    assert p.returncode == 0 and json.loads(p.stdout)["selected"]["distance_mm"] == 0.2
    p = run_cli("tolerance", *args, "--index-deg", "nan", "--json")
    assert p.returncode == 2 and json.loads(p.stdout)["command"] == "tolerance"
