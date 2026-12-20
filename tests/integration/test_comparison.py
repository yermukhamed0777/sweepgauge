import json
from dataclasses import replace

import pytest
from conftest import run_cli

from sweepgauge import InputError, compare, load_config
from sweepgauge import comparison as pair


def designs(examples, name="hinge"):
    return tuple(load_config(examples[name] / f"{file}.yaml") for file in ("check", "revised"))


def test_hinge_decisions(examples):
    a, b = designs(examples)
    report = compare(a, b)
    assert report["exit_code"] == 0 and report["baseline"]["status"] == "FAIL"
    assert report["changed_parts"] == ["fixed"]
    assert len(report["poses"]) == 1
    row = report["poses"][0]
    assert row["q"] == 90 and row["gap_delta_mm"] == pytest.approx(9)
    assert row["baseline"]["volume_mm3"] == pytest.approx(8)
    margin = report["candidate"]["screened_margin_mm"]
    assert 1 < margin < 2
    assert compare(a, b, reserve_mm=margin)["status"] == "RESERVE_UNPROVEN"
    assert compare(b, a)["exit_code"] == 1
    assert compare(b, b)["changed_parts"] == []


def test_replay_is_measured_and_can_block(examples, monkeypatch):
    a, b = (load_config(examples[name] / "check.yaml") for name in ("rotor", "control"))
    doc = compare(a, b)
    row = next(r for r in doc["poses"] if r["q"] == 0.375)
    assert row["candidate"]["extra_measurement"]
    assert not row["baseline"]["extra_measurement"]
    assert row["baseline"]["geometry"] == "OVERLAP"
    assert row["gap_delta_mm"] == pytest.approx(0.80003808, abs=1e-6)
    original = pair._read_at

    def inconsistent(result, q):
        m, extra = original(result, q)
        if extra and result.config is b:
            m = replace(m, gap_for_policy_mm=0.051)
        return m, extra

    monkeypatch.setattr(pair, "_read_at", inconsistent)
    conflict = compare(a, b)
    assert conflict["candidate_bound_conflict"] and conflict["exit_code"] == 3


@pytest.mark.parametrize("reserve", [-1, float("nan"), float("inf")])
def test_invalid_reserve(examples, reserve):
    with pytest.raises(InputError):
        compare(*designs(examples), reserve_mm=reserve)


def test_incompatible_or_stale(examples):
    a, b = designs(examples)
    for other in (
        replace(b, motion=replace(b.motion, end=120)),
        replace(b, checks=replace(b.checks, required_gap_mm=0.1)),
        replace(b, sampling=replace(b.sampling, max_depth=3)),
    ):
        with pytest.raises(InputError, match="identical"):
            compare(a, other)
    with pytest.raises(InputError, match="changed"):
        compare(a, replace(b, fixed=replace(b.fixed, digest="0" * 64)))


def test_uniform_never_passes(examples):
    a, b = designs(examples)
    sampling = replace(b.sampling, mode="uniform", intervals=4)
    result = compare(replace(a, sampling=sampling), replace(b, sampling=sampling))
    assert result["exit_code"] == 3 and result["candidate"]["screened_margin_mm"] is None


def test_cli(examples):
    paths = [str(examples["hinge"] / f"{name}.yaml") for name in ("check", "revised")]
    p = run_cli("compare", *paths)
    assert p.returncode == 0 and "Gap change (mm)" in p.stdout
    p = run_cli("compare", *paths, "--reserve-mm", "2", "--json")
    assert p.returncode == 3 and json.loads(p.stdout)["status"] == "RESERVE_UNPROVEN"
    p = run_cli("compare", *paths, "--reserve-mm", "nan", "--json")
    assert p.returncode == 2 and json.loads(p.stdout)["command"] == "compare"
