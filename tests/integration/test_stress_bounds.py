"""Algorithmic stress evidence for curved bounds, LCA cancellation and budget starvation.

Every geometry here is synthetic and generated in the test session; the dense
OCCT oracle sweeps in this module are independent of the adaptive planner.
"""

from __future__ import annotations

import json
import math
import time
from fractions import Fraction
from pathlib import Path
from typing import Any

import jsonschema
import pytest
import yaml
from conftest import run_cli

from sweepgauge import load_assembly
from sweepgauge.analysis import analyze
from sweepgauge.assembly import _branches, _load_part, _occt, _placed, analyze_assembly
from sweepgauge.config import load_config
from sweepgauge.geometry.occt import available, write_synthetic_step
from sweepgauge.model import PartRef, sanitize
from sweepgauge.motion import pose_matrix

pytestmark = pytest.mark.skipif(not available(), reason="OCCT backend unavailable")

ROOT = Path(__file__).resolve().parents[2]
CAM_PHI_DEG = 1.4
CAM_ALIGN_Q_DEG = CAM_PHI_DEG


def _write_yaml(path: Path, document: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf8")
    return path


def _cam_shapes(gap: float) -> tuple[Any, Any]:
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

    base = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(0, 0, -2), gp_Dir(0, 0, 1)), 40.0, 4.0).Shape()
    offset = 42.0 / math.sqrt(2.0)
    lug = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(offset, offset, -2), gp_Dir(0, 0, 1)), 3.0, 4.0).Shape()
    fused = BRepAlgoAPI_Fuse(base, lug)
    assert fused.IsDone()
    cam = fused.Shape()
    radius = 48.0 + gap
    angle = math.radians(45.0 + CAM_PHI_DEG)
    post = BRepPrimAPI_MakeCylinder(
        gp_Ax2(gp_Pnt(radius * math.cos(angle), radius * math.sin(angle), -2), gp_Dir(0, 0, 1)),
        3.0,
        4.0,
    ).Shape()
    return cam, post


@pytest.fixture(scope="module")
def cam_fixture(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("stress_cam")
    for label, gap in (("near", 0.55), ("over", -0.004)):
        cam, post = _cam_shapes(gap)
        write_synthetic_step(folder / f"cam_{label}.step", cam)
        write_synthetic_step(folder / f"post_{label}.step", post)
    return folder


def _cam_config(
    folder: Path, fixture: Path, label: str, *, clearance: float, depth: int = 8, budget: int = 1025
) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for name in (f"cam_{label}.step", f"post_{label}.step"):
        target = folder / name
        if not target.exists():
            target.write_bytes((fixture / name).read_bytes())
    document = {
        "schema_version": 1,
        "name": "EccentricCam",
        "units": "mm",
        "moving": {"id": "Cam", "file": f"cam_{label}.step"},
        "fixed": {"id": "Post", "file": f"post_{label}.step"},
        "motion": {
            "kind": "revolute",
            "origin_mm": [0, 0, 0],
            "axis": [0, 0, 1],
            "start_deg": -2,
            "end_deg": 8,
        },
        "sampling": {
            "mode": "adaptive",
            "max_depth": depth,
            "max_evaluations": budget,
            "min_span_deg": 1e-4,
        },
        "checks": {
            "min_clearance_mm": clearance,
            "numerical_allowance_mm": 1e-6,
            "contact_band_mm": 1e-6,
            "volume_tolerance_mm3": 1e-9,
        },
    }
    return _write_yaml(folder / f"check_{label}_{clearance:g}.yaml", document)


def _oracle_distances(
    api: Any, moving: Any, fixed: Any, motion: Any, samples: int
) -> list[tuple[float, float]]:
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape

    values: list[tuple[float, float]] = []
    for index in range(samples):
        q = motion.start + (motion.end - motion.start) * index / (samples - 1)
        placed = _placed(api, moving, pose_matrix(motion, q))
        extrema = BRepExtrema_DistShapeShape(placed, fixed)
        assert extrema.IsDone() and extrema.NbSolution() > 0
        values.append((q, float(extrema.Value())))
    return values


def test_curved_cam_micro_overlap_fails_both_modes(cam_fixture: Path, tmp_path: Path) -> None:
    path = _cam_config(tmp_path, cam_fixture, "over", clearance=0.001)
    cfg = load_config(path)
    plain = analyze(cfg)
    tight = analyze(cfg, tight_bounds=True)
    assert plain.status == tight.status == "FAIL"
    assert plain.exit_code == tight.exit_code == 1
    assert plain.backend["reach_bound_method"] == "aabb_corner"
    assert tight.backend["reach_bound_method"] == "curved_certified"
    assert tight.backend["reach_bound_fallback"] is None
    assert plain.backend["enclosing_radius_mm"] == pytest.approx(math.sqrt(40.0**2 + 40.0**2), abs=0.02)
    assert tight.backend["enclosing_radius_mm"] < 46.0
    for result in (plain, tight):
        overlaps = [
            sample
            for sample in result.samples
            if sample.geometry_state == "OVERLAP"
            and (sample.common_volume_mm3 or 0.0) > cfg.checks.volume_tolerance_mm3
        ]
        assert overlaps, "micro-overlap must produce a positive-volume witness"
        hit = overlaps[0]
        assert abs(hit.q - CAM_ALIGN_Q_DEG) < 0.75, "overlap window must stay within 1.5 degrees"
        assert hit.threshold_state == "BELOW"
        assert (hit.common_volume_mm3 or 0.0) < 1e-3
    # CLI exits agree with the API status.
    out = tmp_path / "cli_over"
    proc = run_cli("check", str(path), "--out", str(out), "--json", "--tight-bounds")
    assert proc.returncode == 1, proc.stderr
    assert json.loads(proc.stdout)["result"]["status"] == "FAIL"


def test_curved_cam_near_miss_screened_with_fewer_tight_evaluations(
    cam_fixture: Path, tmp_path: Path
) -> None:
    path = _cam_config(tmp_path, cam_fixture, "near", clearance=0.5)
    cfg = load_config(path)
    plain = analyze(cfg)
    tight = analyze(cfg, tight_bounds=True)
    assert plain.status == tight.status == "SCREENED_UNDER_ASSUMPTIONS"
    assert plain.exit_code == tight.exit_code == 0
    assert tight.counts["evaluations"] < plain.counts["evaluations"]
    assert tight.backend["reach_bound_method"] == "curved_certified"
    assert tight.backend["enclosing_radius_mm"] < plain.backend["enclosing_radius_mm"]

    backend = tight.backend
    native_probe = _occt()
    cam_part = PartRef(cam_fixture / "cam_near.step", "Cam", "cam_near.step", cfg.moving.digest)
    post_part = PartRef(cam_fixture / "post_near.step", "Post", "post_near.step", cfg.fixed.digest)
    cam_shape, _ = _load_part(cam_part, native_probe)
    post_shape, _ = _load_part(post_part, native_probe)
    oracle = _oracle_distances(native_probe, cam_shape, post_shape, cfg.motion, 257)
    assert backend["reach_bound_method"] == "curved_certified"

    by_q = {round(sample.q, 12): sample for sample in tight.samples}
    violations = 0
    checks = 0
    for leaf in tight.leaves:
        if leaf.displacement_mm is None or leaf.lower_estimate_mm is None:
            continue
        midpoint = min(tight.samples, key=lambda sample: abs(sample.q - (leaf.lo + leaf.hi) / 2.0))
        assert abs(midpoint.q - (leaf.lo + leaf.hi) / 2.0) < 1e-12
        center = by_q[round(midpoint.q, 12)]
        distance = center.raw_distance_mm
        assert distance is not None and center.trust_distance
        for q, observed in oracle:
            if leaf.lo - 1e-12 <= q <= leaf.hi + 1e-12:
                checks += 1
                if observed < distance - leaf.displacement_mm - 1e-7:
                    violations += 1
    assert checks >= 257
    assert violations == 0

    cli_out = tmp_path / "cli_near"
    proc = run_cli("check", str(path), "--out", str(cli_out), "--json", "--tight-bounds")
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["result"]["status"] == "SCREENED_UNDER_ASSUMPTIONS"
    assert payload["kernel"]["reach_bound_method"] == "curved_certified"


@pytest.fixture(scope="module")
def turret_manifest(tmp_path_factory: pytest.TempPathFactory) -> Path:
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt

    folder = tmp_path_factory.mktemp("stress_turret")
    write_synthetic_step(folder / "base.step", BRepPrimAPI_MakeBox(gp_Pnt(-10, -10, -5), 20, 20, 10).Shape())
    write_synthetic_step(folder / "turret.step", BRepPrimAPI_MakeBox(gp_Pnt(114, -4, -3), 12, 8, 6).Shape())
    write_synthetic_step(folder / "sensor.step", BRepPrimAPI_MakeBox(gp_Pnt(114, 6, -5), 10, 4, 10).Shape())
    write_synthetic_step(folder / "slide.step", BRepPrimAPI_MakeBox(gp_Pnt(114, 11.8, -5), 10, 4, 10).Shape())
    document = {
        "schema_version": 2,
        "name": "Turret",
        "units": "mm",
        "parts": [
            {"id": "Base", "file": "base.step", "joint": {"kind": "fixed"}},
            {
                "id": "Turret",
                "parent": "Base",
                "file": "turret.step",
                "joint": {
                    "kind": "revolute",
                    "origin_mm": [0, 0, 0],
                    "axis": [0, 0, 1],
                    "values_deg": [0, 180],
                },
            },
            {"id": "SensorMount", "parent": "Turret", "file": "sensor.step", "joint": {"kind": "fixed"}},
            {
                "id": "SlideFinger",
                "parent": "Turret",
                "file": "slide.step",
                "joint": {"kind": "prismatic", "axis": [1, 0, 0], "values_mm": [0, 2]},
            },
        ],
        "sampling": {"max_depth": 10, "max_poses_per_pair": 257},
        "checks": {
            "min_clearance_mm": 1.0,
            "numerical_allowance_mm": 1e-6,
            "contact_band_mm": 1e-6,
            "volume_tolerance_mm3": 1e-9,
        },
    }
    return _write_yaml(folder / "check.yaml", document)


def _lca(model: Any, a: str, b: str) -> str | None:
    links = {link.part.id: link for link in model.links}
    chains: dict[str, list[str]] = {}
    for key in (a, b):
        chain: list[str] = []
        cursor: str | None = key
        while cursor is not None:
            chain.append(cursor)
            cursor = links[cursor].parent
        chains[key] = chain[::-1]
    common: str | None = None
    for left, right in zip(chains[a], chains[b], strict=False):
        if left != right:
            break
        common = left
    return common


def test_turret_lca_relative_bounds_and_dense_oracle(turret_manifest: Path, monkeypatch) -> None:
    import sweepgauge.assembly as assembly_module

    model = load_assembly(turret_manifest)
    links = {link.part.id: link for link in model.links}
    assert _lca(model, "SensorMount", "SlideFinger") == "Turret"
    branches = _branches(links, "SensorMount", "SlideFinger")
    assert branches["SensorMount"][0].part.id == "SensorMount"
    assert branches["SlideFinger"][0].part.id == "SlideFinger"
    assert all(link.part.id != "Turret" for branch in branches.values() for link in branch)

    lca_result = analyze_assembly(model, tight_bounds=True)
    assert lca_result["status"] == "SCREENED_UNDER_ASSUMPTIONS"
    assert lca_result["exit_code"] == 0
    assert lca_result["pair_count"] == 6
    assert lca_result["reach_bounds"]["methods"]["Turret"] == "conservative_hull"
    lca_evaluations = lca_result["evaluations"]

    original = assembly_module._branches

    def root_frame(links_map: dict[str, Any], a: str, b: str) -> dict[str, list[Any]]:
        chains: dict[str, list[Any]] = {}
        for key in (a, b):
            chain: list[Any] = []
            cursor: str | None = key
            while cursor is not None:
                link = links_map[cursor]
                chain.append(link)
                cursor = link.parent
            chains[key] = chain[::-1]
        return chains

    monkeypatch.setattr(assembly_module, "_branches", root_frame)
    root_result = analyze_assembly(model, tight_bounds=False)
    monkeypatch.setattr(assembly_module, "_branches", original)
    assert root_result["evaluations"] >= 3 * lca_evaluations
    assert root_result["status"] == "UNRESOLVED"

    native_probe = _occt()
    solids: dict[str, Any] = {}
    for link in model.links:
        solids[link.part.id], _meta = _load_part(link.part, native_probe)
    oracle_poses = 201
    oracle: dict[tuple[str, str], list[tuple[float, float]]] = {}
    for pair in lca_result["pairs"]:
        a, b = pair["a"], pair["b"]
        samples: list[tuple[float, float]] = []
        from OCP.BRepExtrema import BRepExtrema_DistShapeShape

        for index in range(oracle_poses):
            t = model.segments * index / (oracle_poses - 1)
            poses = model.transforms(t)
            extrema = BRepExtrema_DistShapeShape(
                _placed(native_probe, solids[a], poses[a]), _placed(native_probe, solids[b], poses[b])
            )
            assert extrema.IsDone() and extrema.NbSolution() > 0
            samples.append((t, float(extrema.Value())))
        oracle[(a, b)] = samples

    checks = 0
    violations = 0
    for pair in lca_result["pairs"]:
        a, b = pair["a"], pair["b"]
        observations = pair["samples"]
        oracle_samples = oracle[(a, b)]
        pair_checks = 0
        for leaf in pair["intervals"]:
            if leaf["state"] != "SCREENED_UNDER_ASSUMPTIONS":
                continue
            displacement = leaf["displacement_mm"]
            assert displacement is not None
            midpoint_t = (leaf["lo"] + leaf["hi"]) / 2.0
            midpoint = min(observations, key=lambda item: abs(item["t"] - midpoint_t))
            assert abs(midpoint["t"] - midpoint_t) < 1e-9
            distance = midpoint["gap_mm"]
            assert distance is not None
            for t, observed in oracle_samples:
                if leaf["lo"] - 1e-12 <= t <= leaf["hi"] + 1e-12:
                    checks += 1
                    pair_checks += 1
                    if observed < distance - displacement - 1e-7:
                        violations += 1
        assert pair_checks > 0, (a, b)
    assert checks >= 6 * 201
    assert violations == 0


def test_zigzag_exact_surface_kiss_fails_deterministically(tmp_path: Path) -> None:
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt

    folder = tmp_path / "zigzag"
    write_synthetic_step(folder / "slider.step", BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), 2, 2, 2).Shape())
    write_synthetic_step(folder / "wall.step", BRepPrimAPI_MakeBox(gp_Pnt(4, 2, 0), 2, 2, 2).Shape())
    path = _write_yaml(
        folder / "check.yaml",
        {
            "schema_version": 2,
            "name": "ZigZagKiss",
            "units": "mm",
            "parts": [
                {
                    "id": "Slider",
                    "file": "slider.step",
                    "joint": {
                        "kind": "prismatic",
                        "axis": [1, 0, 0],
                        "values_mm": [0, 10, 0, 10],
                    },
                },
                {"id": "Wall", "file": "wall.step", "joint": {"kind": "fixed"}},
            ],
            "sampling": {"max_depth": 8, "max_poses_per_pair": 257},
            "checks": {
                "min_clearance_mm": 0.0,
                "numerical_allowance_mm": 1e-6,
                "contact_band_mm": 1e-6,
                "volume_tolerance_mm3": 1e-9,
            },
        },
    )
    model = load_assembly(path)
    assert model.segments == 3
    first = analyze_assembly(model)
    second = analyze_assembly(model)
    assert json.dumps(sanitize(first), allow_nan=False) == json.dumps(sanitize(second), allow_nan=False)
    assert first["status"] == "FAIL"
    assert first["exit_code"] == 1
    assert first["status"] != "SCREENED_UNDER_ASSUMPTIONS"
    pair = first["pairs"][0]
    assert pair["status"] == "FAIL"
    critical = pair["critical"]
    assert critical["gap_mm"] == 0.0
    assert critical["volume_mm3"] == 0.0
    assert critical["geometry"] == "CONTACT_OR_UNRESOLVED_OVERLAP"
    assert critical["threshold"] == "BELOW"
    contact_samples = [sample for sample in pair["samples"] if sample["gap_mm"] == 0.0]
    assert len(contact_samples) >= 3
    assert {sample["t"] for sample in contact_samples} >= {0.5, 1.5, 2.5}
    clear_samples = [sample for sample in pair["samples"] if sample["gap_mm"] > 1.0]
    assert clear_samples, "zig-zag reversals must recover clearance away from contact windows"
    intervals = pair["intervals"]
    assert all(leaf["state"] == "FAIL" for leaf in intervals)
    cursor = Fraction(0)
    for leaf in sorted(intervals, key=lambda item: item["lo"]):
        lo, hi = Fraction(leaf["lo"]), Fraction(leaf["hi"])
        assert lo == cursor and hi > lo
        cursor = hi
    assert cursor == Fraction(model.segments)

    for clearance in (0.0, 0.08):
        document = yaml.safe_load(path.read_text(encoding="utf8"))
        document["checks"]["min_clearance_mm"] = clearance
        variant = _write_yaml(folder / f"kiss_{clearance:g}.yaml", document)
        result = analyze_assembly(load_assembly(variant))
        assert result["status"] == "FAIL"
        assert result["exit_code"] == 1
        assert result["status"] != "SCREENED_UNDER_ASSUMPTIONS"


def test_budget_starvation_narrow_dip_unresolved(cam_fixture: Path, tmp_path: Path) -> None:
    path = _cam_config(tmp_path, cam_fixture, "near", clearance=0.58, depth=2, budget=5)
    cfg = load_config(path)
    result = analyze(cfg, tight_bounds=True)
    assert result.status == "UNRESOLVED"
    assert result.exit_code == 3
    assert result.status != "SCREENED_UNDER_ASSUMPTIONS"
    assert result.counts["evaluations"] == 5
    assert min(sample.gap_for_policy_mm or 0.0 for sample in result.samples) > 0.58
    assert len(result.leaves) == 4
    assert all(leaf.depth == 2 for leaf in result.leaves)
    assert all(leaf.classification == "UNRESOLVED" for leaf in result.leaves)
    assert all("evaluation budget exhausted" in (leaf.reason or "") for leaf in result.leaves)
    assert result.plan["max_depth"] == 2 and result.plan["max_evaluations"] == 5
    assert "evaluation budget exhausted before midpoint" in result.plan["terminal_reasons"]
    cursor = Fraction(-2)
    for leaf in result.leaves:
        assert leaf.exact_lo == cursor
        assert leaf.exact_hi is not None and leaf.exact_hi > leaf.exact_lo
        cursor = leaf.exact_hi
    assert cursor == Fraction(8)

    out = tmp_path / "budget_cli"
    proc = run_cli("check", str(path), "--out", str(out), "--json", "--tight-bounds")
    assert proc.returncode == 3, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["result"]["status"] == "UNRESOLVED"
    assert payload["result"]["counts"]["evaluations"] == 5
    assert all(leaf["depth"] == 2 for leaf in payload["interval_leaves"])
    assert all("evaluation budget exhausted" in leaf["reason"] for leaf in payload["interval_leaves"])


def _make_sixteen_part_manifest(folder: Path) -> Path:
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

    parts: list[dict[str, Any]] = []
    for index in range(16):
        column, row = index % 4, index // 4
        x, y = column * 10.0, row * 10.0
        if index == 15:
            shape = BRepPrimAPI_MakeCylinder(
                gp_Ax2(gp_Pnt(x + 1, y + 1, -1), gp_Dir(0, 0, 1)), 1.0, 2.0
            ).Shape()
        else:
            shape = BRepPrimAPI_MakeBox(gp_Pnt(x, y, 0), 2, 2, 2).Shape()
        write_synthetic_step(folder / f"p{index:02d}.step", shape)
        entry: dict[str, Any] = {"id": f"Part{index:02d}", "file": f"p{index:02d}.step"}
        if index == 0:
            entry["joint"] = {"kind": "fixed"}
        elif index in (1, 6):
            entry["parent"] = "Part00"
            entry["joint"] = {
                "kind": "prismatic",
                "axis": [1, 0, 0] if index == 1 else [0, 1, 0],
                "values_mm": [0, 2],
            }
        elif index in (2, 3, 7):
            entry["parent"] = "Part01" if index in (2, 3) else "Part06"
            entry["joint"] = {"kind": "fixed"}
        else:
            entry["parent"] = "Part00"
            entry["joint"] = {"kind": "fixed"}
        parts.append(entry)
    document = {
        "schema_version": 2,
        "name": "SixteenParts",
        "units": "mm",
        "parts": parts,
        "sampling": {"max_depth": 6, "max_poses_per_pair": 129},
        "checks": {
            "min_clearance_mm": 1.0,
            "numerical_allowance_mm": 1e-6,
            "contact_band_mm": 1e-6,
            "volume_tolerance_mm3": 1e-9,
        },
    }
    return _write_yaml(folder / "check.yaml", document)


def test_sixteen_part_assembly_deterministic_cached_and_bounded(tmp_path: Path, monkeypatch) -> None:
    import sweepgauge.assembly as assembly_module

    folder = tmp_path / "many"
    path = _make_sixteen_part_manifest(folder)
    manifest = yaml.safe_load(path.read_text(encoding="utf8"))
    schema = json.loads((ROOT / "schemas" / "assembly-v2.json").read_text(encoding="utf8"))
    jsonschema.validate(manifest, schema)
    model = load_assembly(path)
    assert len(model.links) == 16

    calls = {"load": 0, "profile": 0}
    original_load = assembly_module._load_part
    original_profile = assembly_module.curved_reach_profile

    def counted_load(*args: Any, **kwargs: Any) -> Any:
        calls["load"] += 1
        return original_load(*args, **kwargs)

    def counted_profile(*args: Any, **kwargs: Any) -> Any:
        calls["profile"] += 1
        return original_profile(*args, **kwargs)

    monkeypatch.setattr(assembly_module, "_load_part", counted_load)
    monkeypatch.setattr(assembly_module, "curved_reach_profile", counted_profile)

    started = time.perf_counter()
    first = analyze_assembly(model, tight_bounds=True)
    first_elapsed = time.perf_counter() - started
    assert calls == {"load": 16, "profile": 1}
    calls.update(load=0, profile=0)
    started = time.perf_counter()
    second = analyze_assembly(model, tight_bounds=True)
    second_elapsed = time.perf_counter() - started
    assert calls == {"load": 16, "profile": 1}
    assert first_elapsed < 30.0 and second_elapsed < 30.0

    text_first = json.dumps(sanitize(first), allow_nan=False)
    text_second = json.dumps(sanitize(second), allow_nan=False)
    assert text_first == text_second
    assert first["schema_version"] == 2
    assert first["command"] == "assembly"
    assert first["status"] == "SCREENED_UNDER_ASSUMPTIONS"
    assert first["exit_code"] == 0
    assert first["pair_count"] == 120
    assert len(first["pairs"]) == 120
    assert first["evaluations"] == 360
    assert sum(pair["evaluations"] for pair in first["pairs"]) == first["evaluations"]
    assert first["counts"] == {
        "FAIL": 0,
        "BUDGET_SHORTFALL": 0,
        "UNRESOLVED": 0,
        "SCREENED_UNDER_ASSUMPTIONS": 120,
    }
    seen = {frozenset((pair["a"], pair["b"])) for pair in first["pairs"]}
    assert len(seen) == 120
    assert first["reach_bounds"]["tight"] is True
    assert first["reach_bounds"]["methods"]["Part15"] == "curved_certified"
    assert first["reach_bounds"]["methods"]["Part00"] == "conservative_hull"
    for pair in first["pairs"]:
        assert {"a", "b", "status", "critical", "evaluations", "samples", "intervals"} <= set(pair)
        assert pair["status"] == "SCREENED_UNDER_ASSUMPTIONS"
        assert pair["evaluations"] == 3
        assert len(pair["samples"]) == 3
