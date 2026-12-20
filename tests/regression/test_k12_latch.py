"""Independent Manifold3D fixture exports. No mesh dependency at test time."""

import math
import shutil
from pathlib import Path

import pytest

from sweepgauge import analyze, load_config
from sweepgauge.errors import InputError
from sweepgauge.geometry.occt import OcctBackend

FX = Path(__file__).resolve().parents[1] / "fixtures" / "k12-advanced"


def test_latch_interference_and_origin() -> None:
    cfg = load_config(FX / "check.yaml")
    pair = OcctBackend().prepare(cfg)
    assert pair.moving.volume_mm3 == pytest.approx(736, abs=1e-6)
    assert pair.fixed.volume_mm3 == pytest.approx(8, abs=1e-6)
    assert pair.moving.aabb_mm == pytest.approx((12, -9, 0, 52, 1, 4), abs=1e-6)
    assert pair.fixed.aabb_mm == pytest.approx((49, -2, 1, 51, 0, 3), abs=1e-6)
    assert cfg.motion.origin_mm == (12, -7, 0)
    result = analyze(cfg)
    assert (result.status, result.exit_code) == ("FAIL", 1)
    assert result.extrema["first_overlap_q"] == 0
    assert next(s for s in result.samples if s.q == 0).common_volume_mm3 == pytest.approx(8, abs=1e-6)
    assert result.counts["witness_leaves"] == 1 and result.counts["unresolved_leaves"] == 0


def test_latch_revision_has_radial_clearance() -> None:
    floor = math.hypot(46, 5) - math.hypot(40, 8)
    assert floor > 0.5
    result = analyze(load_config(FX / "revised.yaml"))
    assert (result.status, result.exit_code) == ("SCREENED_UNDER_ASSUMPTIONS", 0)
    assert all(s.gap_for_policy_mm >= floor - 1e-6 for s in result.samples)
    assert result.counts["screened_leaves"] == len(result.leaves) > 0


def test_latch_sparse_endpoints() -> None:
    r = analyze(load_config(FX / "endpoints.yaml"))
    assert (r.status, r.exit_code) == ("SAMPLED_ONLY", 3)
    assert [s.q for s in r.samples] == [-30, 30]
    # Distances from independent modeler, checked against two mesh densities.
    assert [s.raw_distance_mm for s in r.samples] == pytest.approx(
        [16.174866058657184, 10.437822173508927], abs=1e-6
    )
    assert r.counts["uniform_leaves"] == 1 and r.counts["unresolved_leaves"] == 0


def test_latch_incompatible_declared_precision(tmp_path: Path) -> None:
    for name in ("check.yaml", "latch.step", "post.step"):
        shutil.copyfile(FX / name, tmp_path / name)
    post = tmp_path / "post.step"
    post.write_text(post.read_text().replace("LENGTH_MEASURE(1.E-7)", "LENGTH_MEASURE(1.E-3)"))
    with pytest.raises(InputError) as error:
        analyze(load_config(tmp_path / "check.yaml"))
    assert error.value.diagnostic.code == "PRECISION_UNSUPPORTED"


def test_unusable_faceted_representation_is_rejected() -> None:
    with pytest.raises(InputError, match="no solid"):
        analyze(load_config(FX.parent / "k12" / "check.yaml"))
