"""Pure kinematics. Expected values are hand-computed, never from production code."""

from __future__ import annotations

import math

import pytest
from conftest import make_config

from sweepgauge.errors import ConfigError
from sweepgauge.motion import (
    apply_matrix,
    cross,
    dot,
    enclosing_radius,
    normalize_axis,
    pose_key,
    pose_matrix,
    rotate_point,
    translate_point,
)

TOL = 1e-9


def close(a: float, b: float, tol: float = TOL) -> None:
    assert abs(a - b) <= tol, f"{a} != {b} (tol {tol})"


def vec_close(a: tuple[float, ...], b: tuple[float, ...], tol: float = TOL) -> None:
    assert len(a) == len(b)
    for x, y in zip(a, b, strict=False):
        close(x, y, tol)


def test_rotate_90_about_z() -> None:
    vec_close(rotate_point((1, 0, 0), (0, 0, 0), (0, 0, 1), 90.0), (0, 1, 0))


def test_rotate_about_parallel_off_origin_axis() -> None:
    vec_close(rotate_point((11, 2, 5), (10, 2, 0), (0, 0, 1), 90.0), (10, 3, 5))


def test_translation_along_non_unit_axis() -> None:
    u = normalize_axis((3, 4, 0))
    vec_close(translate_point((1, 1, 1), u, 5.0), (4, 5, 1))


def test_negative_angle_reverses() -> None:
    vec_close(rotate_point((1, 0, 0), (0, 0, 0), (0, 0, 1), -90.0), (0, -1, 0))


def test_reversed_axis_reversed_sign_same_pose() -> None:
    a = rotate_point((1, 2, 3), (0.5, -1, 2), (0, 0, 1), 37.0)
    b = rotate_point((1, 2, 3), (0.5, -1, 2), (0, 0, -1), -37.0)
    vec_close(a, b, 1e-12)


def test_non_cardinal_axis_and_point_on_axis() -> None:
    u = normalize_axis((1, 2, 3))
    on_axis = (10 * u[0], 10 * u[1], 10 * u[2])
    vec_close(rotate_point(on_axis, (0, 0, 0), u, 123.0), on_axis, 1e-12)
    off = (1.0, -2.0, 0.5)
    rotated = rotate_point(off, (0, 0, 0), u, 123.0)
    close(dot(rotated, u), dot(off, u), 1e-12)
    close(math.dist(rotated, (0, 0, 0)), math.dist(off, (0, 0, 0)), 1e-12)


def test_zero_and_full_turn_identity() -> None:
    for q in (0.0, 360.0, -360.0):
        vec_close(rotate_point((3, -4, 7), (1, 2, -3), (0, 0, 1), q), (3, -4, 7), 1e-10)


def test_axis_validation() -> None:
    with pytest.raises(ConfigError):
        normalize_axis((0, 0, 0))
    with pytest.raises(ConfigError):
        normalize_axis((1e-15, 0, 0))


def test_matrix_is_orthonormal_det_one_and_matches_RODRIGUES(tmp_path) -> None:  # type: ignore[no-untyped-def]
    cfg = make_config(tmp_path, axis=(1.0, 2.0, 3.0), origin=(4.0, -2.0, 1.0))
    m = pose_matrix(cfg.motion, 47.0)
    assert m[3] == (0.0, 0.0, 0.0, 1.0)
    r = [list(row[:3]) for row in m[:3]]
    for i in range(3):
        close(dot(tuple(r[i]), tuple(r[i])), 1.0, 1e-12)
        for j in range(i + 1, 3):
            close(dot(tuple(r[i]), tuple(r[j])), 0.0, 1e-12)
    det = (
        r[0][0] * (r[1][1] * r[2][2] - r[1][2] * r[2][1])
        - r[0][1] * (r[1][0] * r[2][2] - r[1][2] * r[2][0])
        + r[0][2] * (r[1][0] * r[2][1] - r[1][1] * r[2][0])
    )
    close(det, 1.0, 1e-12)
    p = (2.0, 5.0, -1.0)
    vec_close(apply_matrix(m, p), rotate_point(p, cfg.motion.origin_mm, cfg.motion.axis, 47.0), 1e-12)


def test_matrix_translation_matches_prismatic(tmp_path) -> None:  # type: ignore[no-untyped-def]
    cfg = make_config(tmp_path, kind="prismatic", axis=(3.0, 4.0, 0.0), start=0, end=8)
    m = pose_matrix(cfg.motion, 5.0)
    vec_close(apply_matrix(m, (1, 1, 1)), (4, 5, 1), 1e-12)


def test_pairwise_distances_preserved_and_rigid_translation_invariance() -> None:
    pts = [(1, 2, 3), (-4, 0, 2), (7, -1, 5), (0, 0, 0)]
    origin = (2, 3, -1)
    u = normalize_axis((1, 1, 0))
    before = [math.dist(a, b) for i, a in enumerate(pts) for b in pts[i + 1 :]]
    moved = [rotate_point(p, origin, u, 63.0) for p in pts]
    after = [math.dist(a, b) for i, a in enumerate(moved) for b in moved[i + 1 :]]
    assert all(abs(a - b) < 1e-12 for a, b in zip(before, after, strict=False))
    shifted = [tuple(p[j] + (10, -5, 3)[j] for j in range(3)) for p in pts]
    origin2 = tuple(origin[j] + (10, -5, 3)[j] for j in range(3))
    moved2 = [rotate_point(p, origin2, u, 63.0) for p in shifted]
    for a, b in zip(moved, moved2, strict=False):
        vec_close(b, tuple(a[j] + (10, -5, 3)[j] for j in range(3)), 1e-12)


def test_scrambled_repeated_calls_are_pure() -> None:
    p = (1, 2, 3)
    expected = rotate_point(p, (0, 0, 0), (0, 0, 1), 33.0)
    for q in (33.0, 5.0, 200.0, 33.0, -90.0, 33.0):
        rotate_point(p, (0, 0, 0), (0, 0, 1), q)
    vec_close(rotate_point(p, (0, 0, 0), (0, 0, 1), 33.0), expected)


def test_enclosing_radius_of_sphere_encloses_100_1() -> None:
    bounds = (99.8999999, -0.1000001, -0.1000001, 100.1000001, 0.1000001, 0.1000001)
    r = enclosing_radius(bounds, (0, 0, 0), (0, 0, 1))
    assert r >= 100.1
    assert r < 100.2


def test_pose_key_exact_midpoints() -> None:
    a, b = pose_key(0.0), pose_key(1.0)
    m = (a + b) / 2
    assert float(m) == 0.5
    assert m != a and m != b
    assert (a + (m - a) / 2) != a


def test_cross_product_hand() -> None:
    vec_close(cross((1, 0, 0), (0, 1, 0)), (0, 0, 1))
