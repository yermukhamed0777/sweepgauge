"""K13 local viewer checks: independent projection inputs, mesh volume and CLI contracts."""

import base64
import hashlib
import json
import re
from dataclasses import replace
from pathlib import Path

import pytest
from conftest import run_cli

from sweepgauge import InputError, OutputError, load_config
from sweepgauge.examples import generate_example
from sweepgauge.viewer import build_scene, render_scene, write_viewer

FX = Path(__file__).resolve().parents[1] / "fixtures" / "k12-advanced"


def volume(mesh: dict) -> float:
    xyz = mesh["v"]
    ids = mesh["t"]
    assert len(ids) % 3 == len(xyz) % 3 == 0
    total = 0.0
    for j in range(0, len(ids), 3):
        a, b, c = [xyz[3 * i : 3 * i + 3] for i in ids[j : j + 3]]
        total += (
            sum(a[i] * (b[(i + 1) % 3] * c[(i + 2) % 3] - b[(i + 2) % 3] * c[(i + 1) % 3]) for i in range(3))
            / 6
        )
    return total


def test_latch_display_world_placement_and_intersection() -> None:
    scene = build_scene(load_config(FX / "check.yaml"), load_config(FX / "revised.yaml"), 3)
    a, b = scene["cases"]
    assert volume(a["moving"]) == pytest.approx(736)
    assert volume(a["fixed"]) == pytest.approx(8)
    assert min(a["moving"]["v"][0::3]) == pytest.approx(12)
    assert [s["q"] for s in a["samples"]] == [-30, 0, 30]
    assert [s["threshold_state"] for s in a["samples"]] == ["ABOVE", "BELOW", "ABOVE"]
    m = a["samples"][2]["transform_row_major"]
    assert [sum(x * y for x, y in zip(row, [12, -7, 0, 1], strict=True)) for row in m] == pytest.approx(
        [12, -7, 0, 1]
    )
    assert volume(a["samples"][1]["intersection"]) == pytest.approx(8)
    assert all("intersection" not in s and s["gap_for_policy_mm"] > 5.47 for s in b["samples"])


def test_slider_display(examples: dict[str, Path]) -> None:
    scene = build_scene(load_config(examples["slider"] / "check.yaml"), frames=33)
    poses = scene["cases"][0]["samples"]
    for s in poses:
        q = s["q"]
        assert s["q_unit"] == "mm"
        assert s["transform_row_major"][0][3] == pytest.approx(q)
        assert s["gap_for_policy_mm"] == pytest.approx(max(0, abs(5 - q) - 2))
        if 3 < q < 7:
            assert volume(s["intersection"]) == pytest.approx(4 * (2 - abs(5 - q)))
        else:
            assert "intersection" not in s


def test_rotor_and_control(examples: dict[str, Path]) -> None:
    a, b = build_scene(
        load_config(examples["rotor"] / "check.yaml"), load_config(examples["control"] / "check.yaml"), 9
    )["cases"]
    assert a["samples"][3]["q"] == 0.375
    assert a["samples"][3]["common_volume_mm3"] == pytest.approx(0.0039148085116385, abs=1e-9)
    assert volume(a["samples"][3]["intersection"]) == pytest.approx(0.0039148085116385, rel=0.02)
    assert all(s["gap_for_policy_mm"] >= 0.8 - 1e-6 for s in b["samples"])


def test_rocker_generation_and_measured_revision(tmp_path: Path) -> None:
    generate_example("rocker", tmp_path)
    a, b = build_scene(load_config(tmp_path / "check.yaml"), load_config(tmp_path / "revised.yaml"), 5)[
        "cases"
    ]
    assert a["samples"][2]["geometry_state"] == "OVERLAP"
    assert all(s["threshold_state"] == "ABOVE" for s in b["samples"])


def test_escaped_data_and_executable_digest() -> None:
    payload = {"name": "</script><script>alert(1)</script> & Ω"}
    html = render_scene(payload)
    assert html.count("</script>") == 2
    assert json.loads(html.split('id="scene">')[1].split("</script>")[0]) == payload
    js = html.split("<script>")[-1].split("</script>")[0]
    assert base64.b64encode(hashlib.sha256(js.encode()).digest()).decode() in html
    assert "default-src 'none'" in html and "<script src=" not in html


@pytest.mark.parametrize("value", [2, 362, True, 2.5])
def test_bad_frames(value) -> None:
    with pytest.raises(InputError):
        build_scene(load_config(FX / "check.yaml"), frames=value)


def test_changed_source_and_incompatible_comparisons(tmp_path: Path) -> None:
    a = load_config(FX / "check.yaml")
    for cfg in [
        replace(a, checks=replace(a.checks, required_gap_mm=1)),
        replace(a, motion=replace(a.motion, axis=(1, 0, 0))),
    ]:
        with pytest.raises(InputError, match="identical motion"):
            write_viewer(a, tmp_path / "result.html", cfg, 3)
    with pytest.raises(InputError, match="changed"):
        build_scene(replace(a, fixed=replace(a.fixed, digest="invalid")), frames=3)
    assert not (tmp_path / "result.html").exists()


def test_cli_writes_portable_file_once(tmp_path: Path) -> None:
    out = tmp_path / "dossier é" / "review.html"
    args = (
        "view",
        str(FX / "check.yaml"),
        "--compare",
        str(FX / "revised.yaml"),
        "--frames",
        "3",
        "--out",
        str(out),
        "--json",
    )
    proc = run_cli(*args)
    assert proc.returncode == 0 and json.loads(proc.stdout)["cases"][0]["overlap_frames"] == 1
    html = out.read_text(encoding="utf8")
    assert str(FX) not in html and not re.search(r"@(CSS|JS|DATA|HASH)@", html)
    assert run_cli(*args).returncode == 2 and out.read_text(encoding="utf8") == html
    with pytest.raises(OutputError):
        write_viewer(load_config(FX / "check.yaml"), tmp_path / "invalid.step", frames=3)


def test_viewer_honors_precision_rejection(tmp_path: Path) -> None:
    with pytest.raises(InputError):
        write_viewer(
            load_config(FX.parent / "freecad-1.1.4" / "precision.yaml"),
            tmp_path / "p.html",
            frames=3,
        )
    assert not list(tmp_path.iterdir())
