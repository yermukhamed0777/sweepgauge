"""Required fixtures with independent analytic truth. No truth function calls product geometry code."""

from __future__ import annotations

import json
import math
import shutil
from pathlib import Path

import jsonschema
import pytest
import yaml
from conftest import run_cli, write_config

from sweepgauge.analysis import analyze
from sweepgauge.config import load_config
from sweepgauge.geometry.occt import OcctBackend, available
from sweepgauge.model import classify_measurement

ROOT = Path(__file__).resolve().parents[2]


def variant(src: Path, out: Path, mutate) -> Path:  # type: ignore[no-untyped-def]
    out.mkdir(parents=True, exist_ok=True)
    for step in src.glob("*.step"):
        shutil.copy(step, out / step.name)
    obj = yaml.safe_load((src / "check.yaml").read_text(encoding="utf-8"))
    mutate(obj)
    return write_config(out, obj)


# ---- independent truth functions -------------------------------------------------


def slider_gap(q: float) -> float:
    return max(0.0, abs(5.0 - q) - 2.0)


def slider_volume(q: float) -> float:
    return 4.0 * max(0.0, 2.0 - abs(5.0 - q))


def sphere_gap(q: float, phi: float, radius: float, tip: float) -> float:
    sep = 2.0 * radius * math.sin(math.radians(abs(q - phi)) / 2.0)
    return max(0.0, sep - 2.0 * tip)


def sphere_volume(q: float, phi: float, radius: float, tip: float) -> float:
    sep = 2.0 * radius * math.sin(math.radians(abs(q - phi)) / 2.0)
    if sep > 2.0 * tip:
        return 0.0
    r, s = tip, sep
    return math.pi * (4.0 * r + s) * (2.0 * r - s) ** 2 / 12.0


def control_gap(q: float, phi: float = 0.37) -> float:
    a = math.radians(q)
    b = math.radians(phi)
    p = (100.0 * math.cos(a), 100.0 * math.sin(a), 0.0)
    f = (101.0 * math.cos(b), 101.0 * math.sin(b), 0.0)
    return max(0.0, math.dist(p, f) - 0.2)


def rotate2(p: tuple[float, float], o: tuple[float, float], deg: float) -> tuple[float, float]:
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    x, y = p[0] - o[0], p[1] - o[1]
    return o[0] + x * c - y * s, o[1] + x * s + y * c


def rect(xmin: float, ymin: float, xmax: float, ymax: float) -> list[tuple[float, float]]:
    return [(xmin, ymin), (xmax, ymin), (xmax, ymax), (xmin, ymax)]


def project(poly, axis):  # type: ignore[no-untyped-def]
    vals = [p[0] * axis[0] + p[1] * axis[1] for p in poly]
    return min(vals), max(vals)


def sat_overlap(a, b) -> bool:  # type: ignore[no-untyped-def]
    for poly in (a, b):
        for i in range(len(poly)):
            p, q = poly[i], poly[(i + 1) % len(poly)]
            axis = (-(q[1] - p[1]), q[0] - p[0])
            norm = math.hypot(*axis)
            axis = (axis[0] / norm, axis[1] / norm)
            amin, amax = project(a, axis)
            bmin, bmax = project(b, axis)
            if amax < bmin or bmax < amin:
                return False
    return True


def point_seg(p, a, b):  # type: ignore[no-untyped-def]
    vx, vy = b[0] - a[0], b[1] - a[1]
    wx, wy = p[0] - a[0], p[1] - a[1]
    l2 = vx * vx + vy * vy
    t = max(0.0, min(1.0, (wx * vx + wy * vy) / l2))
    return math.dist(p, (a[0] + t * vx, a[1] + t * vy))


def seg_seg(a1, a2, b1, b2):  # type: ignore[no-untyped-def]
    def cross(o, a, b):  # type: ignore[no-untyped-def]
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    d1, d2 = cross(b1, b2, a1), cross(b1, b2, a2)
    d3, d4 = cross(a1, a2, b1), cross(a1, a2, b2)
    if ((d1 > 0 > d2) or (d1 < 0 < d2)) and ((d3 > 0 > d4) or (d3 < 0 < d4)):
        return 0.0
    return min(
        point_seg(a1, b1, b2),
        point_seg(a2, b1, b2),
        point_seg(b1, a1, a2),
        point_seg(b2, a1, a2),
    )


def poly_distance(a, b) -> float:  # type: ignore[no-untyped-def]
    if sat_overlap(a, b):
        return 0.0
    best = float("inf")
    for i in range(len(a)):
        for j in range(len(b)):
            best = min(best, seg_seg(a[i], a[(i + 1) % len(a)], b[j], b[(j + 1) % len(b)]))
    return best


# ---- fixture table ----------------------------------------------------------------


@pytest.mark.skipif(not available(), reason="backend unavailable")
def test_fixture_a_slider_numerical_table(examples: dict[str, Path]) -> None:
    cfg = load_config(examples["slider"] / "check.yaml")
    backend = OcctBackend()
    prepared = backend.prepare(cfg)
    qs = [0, 2.75, 3, 3.25, 5, 7, 8]
    gaps = [3, 0.25, 0, 0, 0, 0, 1]
    volumes = [0, 0, 0, 1, 8, 0, 0]
    for q, eg, ev in zip(qs, gaps, volumes, strict=False):
        m = classify_measurement(backend.measure(prepared, float(q), f"p{q}"), cfg.checks)
        assert abs(m.raw_distance_mm - slider_gap(float(q))) <= 1e-6
        assert abs(m.common_volume_mm3 - slider_volume(float(q))) <= 1e-6
        assert abs(m.raw_distance_mm - eg) <= 1e-6
        assert abs(m.common_volume_mm3 - ev) <= 1e-6


@pytest.mark.skipif(not available(), reason="backend unavailable")
def test_fixture_b_rotor_analytic_window(examples: dict[str, Path], tmp_path: Path) -> None:
    phi = 0.37
    offset = math.degrees(2 * math.asin(0.2 / 200))
    low, high = phi - offset, phi + offset
    assert abs(low - 0.255408421875) < 1e-9
    assert abs(high - 0.484591578125) < 1e-9
    cfg = load_config(examples["rotor"] / "check.yaml")
    backend = OcctBackend()
    prepared = backend.prepare(cfg)
    m = classify_measurement(backend.measure(prepared, 0.375, "p0.375"), cfg.checks)
    assert low < 0.375 < high
    assert abs(m.common_volume_mm3 - sphere_volume(0.375, phi, 100.0, 0.1)) < 1e-6
    assert m.geometry_state == "OVERLAP"

    u1 = variant(
        examples["rotor"],
        tmp_path / "u1",
        lambda o: o.update(sampling={"mode": "uniform", "intervals": 1, "max_evaluations": 3}),
    )
    u2 = variant(
        examples["rotor"],
        tmp_path / "u2",
        lambda o: o.update(sampling={"mode": "uniform", "intervals": 2, "max_evaluations": 3}),
    )
    r1 = analyze(load_config(u1))
    r2 = analyze(load_config(u2))
    assert r1.status == "SAMPLED_ONLY" and r1.exit_code == 3
    assert r2.status == "FAIL" and r2.exit_code == 1
    assert (
        abs(
            classify_measurement(backend.measure(prepared, 0.5, "p0.5"), cfg.checks).raw_distance_mm
            - sphere_gap(0.5, phi, 100.0, 0.1)
        )
        < 1e-6
    )


@pytest.mark.skipif(not available(), reason="backend unavailable")
def test_fixture_c_clear_control(examples: dict[str, Path], tmp_path: Path) -> None:
    cfg = load_config(examples["control"] / "check.yaml")
    backend = OcctBackend()
    prepared = backend.prepare(cfg)
    for q in (0.0, 0.25, 0.37, 0.5, 0.75, 1.0):
        m = classify_measurement(backend.measure(prepared, q, f"p{q}"), cfg.checks)
        assert abs(m.raw_distance_mm - control_gap(q)) < 1e-6
        assert m.common_volume_mm3 == 0.0
    # exact continuous optimum at alignment, by reverse triangle inequality
    assert abs(control_gap(0.37) - 0.8) < 1e-9
    res = analyze(cfg)
    assert res.status == "SCREENED_UNDER_ASSUMPTIONS"
    assert res.exit_code == 0
    assert all(m.threshold_state == "ABOVE" for m in res.samples)
    assert min(m.gap_for_policy_mm for m in res.samples) > 0.8  # sampled minimum is not the optimum

    low = variant(
        examples["control"],
        tmp_path / "low",
        lambda o: o.update(sampling={"mode": "uniform", "intervals": 4, "max_evaluations": 10}),
    )
    assert analyze(load_config(low)).status == "SAMPLED_ONLY"
    tiny = variant(examples["control"], tmp_path / "tiny", lambda o: o["sampling"].update(max_evaluations=3))
    tr = analyze(load_config(tiny))
    assert tr.status == "UNRESOLVED" and tr.exit_code == 3
    assert tr.counts["evaluations"] <= 3


def test_fixture_e_hinge_reference(examples: dict[str, Path], tmp_path: Path) -> None:
    arm0 = rect(10, 1, 50, 3)
    stop = rect(9, 31, 11, 33)
    revised = rect(9, 51, 11, 53)
    for q in (0.0, 45.0, 90.0, 135.0, 180.0):
        arm = [rotate2(p, (10, 2), q) for p in arm0]
        expected = poly_distance(arm, stop)
        if q in (0.0, 180.0):
            assert abs(expected - 28.0) < 1e-9
        if q == 90.0:
            assert expected == 0.0
        if not available():
            continue
        cfg = load_config(examples["hinge"] / "check.yaml")
        m = classify_measurement(OcctBackend().measure(OcctBackend().prepare(cfg), q, f"p{q}"), cfg.checks)
        assert abs(m.raw_distance_mm - expected) < 1e-5, (q, m.raw_distance_mm, expected)
    arm180 = [rotate2(p, (10, 2), 180.0) for p in arm0]
    assert poly_distance(arm180, revised) > 2 + math.hypot(40, 1)
    if available():
        revised_cfg = load_config(examples["hinge"] / "revised.yaml")
        res = analyze(revised_cfg)
        assert res.status == "SCREENED_UNDER_ASSUMPTIONS"
        assert res.exit_code == 0


def test_fixture_f_phase_counts() -> None:
    cases = [(i + 0.5) / 1000 for i in range(1000)]
    counts = {}
    for n in (1, 4, 5):
        missed_overlap = missed_gap = 0
        for phi in cases:
            gaps = [sphere_gap(i / n, phi, 100.0, 0.1) for i in range(n + 1)]
            missed_overlap += int(min(gaps) > 0.0)
            missed_gap += int(min(gaps) > 0.05)
        counts[n] = (missed_overlap, missed_gap)
    assert counts[1] == (770, 714)
    assert counts[4] == (80, 0)
    assert counts[5] == (0, 0)


def test_fixture_f_clear_and_nearly_tangent() -> None:
    # analytic clear case and tangent case, independent of product geometry
    assert control_gap(0.37) == pytest.approx(0.8, abs=1e-9)
    assert sphere_gap(0.37 + math.degrees(2 * math.asin(0.2 / 200)), 0.37, 100.0, 0.1) == pytest.approx(
        0.0, abs=1e-9
    )


def test_result_schema_round_trip(examples: dict[str, Path], tmp_path: Path) -> None:
    out = tmp_path / "report"
    p = run_cli("check", str(examples["control"] / "check.yaml"), "--out", str(out), "--json")
    assert p.returncode == 0
    doc = json.loads((out / "result.json").read_text(encoding="utf-8"))
    schema = json.loads((ROOT / "schemas" / "result-v1.json").read_text(encoding="utf-8"))
    jsonschema.validate(doc, schema)
    config_schema = json.loads((ROOT / "schemas" / "config-v1.json").read_text(encoding="utf-8"))
    jsonschema.validate(doc["config"], config_schema)
    assert json.loads(p.stdout) == doc


def test_no_absolute_paths_or_nan(examples: dict[str, Path], tmp_path: Path) -> None:
    out = tmp_path / "report"
    p = run_cli("check", str(examples["rotor"] / "check.yaml"), "--out", str(out), "--json")
    assert p.returncode == 1
    text = (out / "result.json").read_text(encoding="utf-8")
    assert "NaN" not in text and "Infinity" not in text
    assert "C:\\" not in text and "/home/" not in text
