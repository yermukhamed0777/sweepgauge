"""K14 synthetic regression inputs. Never import these as physical data."""

import importlib.util
import json
import math
import subprocess
import sys
from pathlib import Path

import pytest

from sweepgauge import load_config
from sweepgauge.geometry.occt import OcctBackend

spec = importlib.util.spec_from_file_location(
    "bench", Path(__file__).resolve().parents[2] / "benchmarks/k14/bench.py"
)
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)


def simulated_record():
    return dict(
        schema="K14.1",
        source="physical-observations",
        notes="unit test only",
        specimen="synthetic",
        dimensions={k: bench.nominal()[k] for k in bench.FIELDS},
        mounts=[
            dict(x=70, y=0, far=145, slide=157, ccw=[-18, -19], cw=[18, 19], travel=[23, 23], control="clear")
            for _ in range(3)
        ],
    )


@pytest.mark.parametrize(("control", "exit_code"), [("clear", 0), ("contact", 1), ("uncertain", 3)])
def test_evaluate_cli_synthetic_only(tmp_path, control, exit_code):
    record = simulated_record()
    record["mounts"][1].update(slide=158, travel=[24, 24.5], control=control)
    readings = tmp_path / "synthetic-only.json"
    readings.write_text(json.dumps(record))
    out = tmp_path / "review"
    proc = subprocess.run(
        [sys.executable, bench.__file__, "evaluate", "--readings", readings, "--out", out],
        cwd=tmp_path,
        capture_output=True,
        timeout=120,
    )
    assert proc.returncode == exit_code, proc.stderr
    doc = json.loads((out / "validation.json").read_text(encoding="utf8"))
    assert (
        doc["verdict"]
        == {0: "CONSISTENT_WITH_ENTERED_BOUNDS", 1: "DISCREPANCY", 3: "INCONCLUSIVE"}[exit_code]
    )
    assert (out / "readings.json").read_bytes() == readings.read_bytes()
    md = (out / "validation.md").read_text(encoding="utf8")
    assert "As-built OCCT" in md and "Nominal CAD" in md and "Propagated interval" in md
    assert (f"Setup 2: control {control}" in md) == bool(exit_code)
    stats = doc["summary"]["travel"]
    assert stats["nominal"]["max_absolute_error"] == 1.5
    assert stats["occt_contact"]["max_absolute_error"] == pytest.approx(0.5)
    assert stats["occt_contact"]["mean_absolute_error"] == pytest.approx(0.5 / 6)
    assert stats["max_repeat_difference"] == 0.5
    for key in bench.CASES:
        assert doc["summary"][key]["within"] == 6
        case = doc["setups"][1]["contact"][key]
        assert case["occt_contact"] == pytest.approx(case["expected"], abs=1e-4)
        assert case["low"] < case["occt_contact"] < case["high"]


def test_evaluate_rejects_bad_scale_before_writing(tmp_path):
    record = simulated_record()
    record["dimensions"]["scale2x"] = 98
    readings = tmp_path / "bad-scale.json"
    readings.write_text(json.dumps(record))
    out = tmp_path / "review"
    p = subprocess.run(
        [sys.executable, bench.__file__, "evaluate", "--readings", readings, "--out", out],
        cwd=tmp_path,
        capture_output=True,
        timeout=30,
    )
    assert p.returncode == 2 and b"scale2x" in p.stderr and not out.exists()


def test_nominal_full_exchange(tmp_path):
    r = bench.verify(bench.nominal(), tmp_path / "cad", True)
    assert r["control_sampled_min_mm"] > r["radial_lower_bound_mm"] > 20
    for case in ("near", "slide"):
        assert r[case + "_max_volume_error_mm3"] < 1e-6
        assert r[case + "_max_gap_error_mm"] < 1e-6
    assert r["near_retry_count"] > 0
    assert r["contact"]["cw"]["expected"] == pytest.approx(18.31769841119847)
    assert r["contact"]["travel"]["expected"] == 23


def test_offset_and_asymmetric_geometry(tmp_path):
    d = dict(bench.nominal(), x=69.2, y=1.4, upper=9.8, lower=10.3, diameter=21.7, slide=156.8, length=121.9)
    model = bench.verify(d, tmp_path / "cad")
    for key in bench.CASES:
        q = model["contact"][key]["expected"]
        assert bench.independent_gap(d, q, key == "travel") == pytest.approx(0, abs=1e-9)
        direction = -1 if key == "cw" else 1
        assert bench.independent_gap(d, q - direction * 0.1, key == "travel") > 0
        assert bench.exact_volume(d, q + direction * 0.1, key == "travel") > 0


def test_error_bounds_and_scaling():
    d = bench.nominal()
    a = bench.expected(d)[0]
    b = bench.expected(dict(d, play=1, u=1))[0]
    for k in a:
        assert b[k][1] < a[k][1] < a[k][0] < a[k][2] < b[k][2]
    assert a["ccw"][0] == -a["cw"][0]
    assert bench.exact_volume(d, 45) == 0
    assert bench.exact_volume(d, 23, True) == 0


@pytest.mark.parametrize("bad", [None, True, math.nan, math.inf, "24", -1, 0, 31])
def test_invalid_inputs(bad):
    record = simulated_record()
    record["dimensions"]["diameter"] = bad
    with pytest.raises(ValueError):
        bench.validate(record)


def test_incomplete_or_wrong_origin():
    r = simulated_record()
    r["mounts"][0]["ccw"].pop()
    with pytest.raises(ValueError):
        bench.validate(r)
    r = simulated_record()
    r["source"] = "synthetic"
    with pytest.raises(ValueError):
        bench.validate(r)
    with pytest.raises(ValueError):
        bench.unique([("x", 2), ("x", 1)])


def test_control_and_outlier_policy(monkeypatch, tmp_path):
    def substitute(d, root):
        return {
            "contact": {
                k: dict(expected=v, low=low, high=h) for k, (v, low, h) in bench.expected(d)[0].items()
            }
        }

    monkeypatch.setattr(bench, "verify", substitute)
    r = simulated_record()
    assert bench.assess(r, tmp_path)["verdict"] == "CONSISTENT_WITH_ENTERED_BOUNDS"
    r["mounts"][0]["control"] = "uncertain"
    assert bench.assess(r, tmp_path)["verdict"] == "INCONCLUSIVE"
    r["mounts"][0]["control"] = "contact"
    assert bench.assess(r, tmp_path)["verdict"] == "DISCREPANCY"
    r["mounts"][0]["control"] = "clear"
    r["mounts"][1]["cw"] = [-18, 18]
    result = bench.assess(r, tmp_path)
    assert result["summary"]["cw"]["within"] == 5 and result["verdict"] == "DISCREPANCY"


@pytest.mark.parametrize("alt,volume", [(1e-8, 100), (1e-3, 99), (math.nan, 99)])
def test_retry_does_not_mask_disagreement(alt, volume, tmp_path):
    bench.write_geometry(bench.nominal(), tmp_path / "cad")
    backend = OcctBackend()
    pair = backend.prepare(load_config(tmp_path / "cad/near.json"))

    class Divergent:
        @staticmethod
        def VolumeProperties_s(shape, props, *_):
            props.Add(props)
            return 0.5

        @staticmethod
        def VolumePropertiesGK_s(shape, props, *_):
            return alt

    class Props:
        def __init__(self):
            self.first = False

        def Add(self, _):
            self.first = True

        def Mass(self):
            return 99 if self.first else volume

    pair.native["api"].update(BRepGProp=Divergent, GProp_GProps=Props)
    m = backend.measure(pair, 15, "test")
    assert m.volume_unresolved and m.common_volume_mm3 is None
