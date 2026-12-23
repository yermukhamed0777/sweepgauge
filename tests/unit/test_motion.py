"""Pure kinematics. Expected values are hand-computed, never from production code."""

from __future__ import annotations

import math
import random

import pytest
from conftest import make_config

from sweepgauge.errors import ConfigError
from sweepgauge.model import MotionConfig
from sweepgauge.motion import (
    apply_matrix,
    cross,
    displacement_bound,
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


def box_vertices(lo: tuple[float, float, float], hi: tuple[float, float, float]):
    from itertools import product

    return tuple((x, y, z) for x, y, z in product(*zip(lo, hi, strict=True)))


def sampled_convex_hull(points: tuple[tuple[float, float, float], ...], seed: int):
    import random

    rng = random.Random(seed)
    for _ in range(200):
        weights = [rng.random() for _ in points]
        total = sum(weights)
        yield tuple(sum(points[i][j] * weights[i] for i in range(len(points))) / total for j in range(3))


def radial_distance(
    p: tuple[float, float, float], origin: tuple[float, float, float], u: tuple[float, float, float]
) -> float:
    relative = (p[0] - origin[0], p[1] - origin[1], p[2] - origin[2])
    projection = dot(relative, u)
    perpendicular = tuple(relative[j] - projection * u[j] for j in range(3))
    return math.sqrt(dot(perpendicular, perpendicular))


def test_polyhedral_radius_is_conservative_and_tighter_for_diagonal_bar() -> None:
    bounds = (0.0, 0.0, 0.0, 10.0, 10.0, 0.0)
    vertices = ((0.0, 0.0, 0.0), (10.0, 10.0, 0.0))
    origin, axis, padding = (10.0, 0.0, 0.0), (0.0, 0.0, 1.0), 2e-6
    aabb = enclosing_radius(bounds, origin, axis)
    tight = enclosing_radius(bounds, origin, axis, points=vertices, padding=padding)
    assert tight < aabb
    close(tight, 10.0 + padding)
    for point in sampled_convex_hull(vertices, 11):
        assert radial_distance(point, origin, axis) <= tight + 1e-9


def test_rotated_box_vertex_bound_is_never_underestimated() -> None:
    bounds = (-1.0, -2.0, -3.0, 1.0, 2.0, 3.0)
    base = box_vertices(bounds[:3], bounds[3:])
    origin, axis = (0.5, -0.25, 1.0), normalize_axis((1.0, 2.0, 3.0))
    for degrees in (0, 13, 47, 91, 200, 317):
        matrix = pose_matrix(MotionConfig("revolute", origin, axis, 0, 1, "deg"), degrees)
        moved = tuple(apply_matrix(matrix, p) for p in base)
        bound = enclosing_radius(bounds, origin, axis, points=moved, padding=1e-6)
        corner = enclosing_radius(bounds, origin, axis)
        assert bound <= corner + 1e-6
        for point in sampled_convex_hull(moved, degrees + 1):
            assert radial_distance(point, origin, axis) <= bound + 1e-9


def test_displacement_bound_covers_seeded_rotations() -> None:
    motion = MotionConfig("revolute", (10.0, 0.0, 0.0), (0.0, 0.0, 1.0), 0, 1, "deg")
    bounds = (0.0, 0.0, 0.0, 10.0, 10.0, 0.0)
    vertices = ((0.0, 0.0, 0.0), (10.0, 10.0, 0.0))
    radius = enclosing_radius(bounds, motion.origin_mm, motion.axis, points=vertices, padding=1e-6)
    fallback = enclosing_radius(bounds, motion.origin_mm, motion.axis, padding=1e-6)
    assert radius <= fallback
    for width in (0.25, 7.0, 90.0, 179.0):
        bound = displacement_bound(motion, radius, width)
        assert bound is not None
        half = width / 2
        for point in sampled_convex_hull(vertices, int(width * 10) + 1):
            center = rotate_point(point, motion.origin_mm, motion.axis, 0.0)
            later = rotate_point(point, motion.origin_mm, motion.axis, half)
            assert math.dist(center, later) <= bound + 1e-9


def _unit_perpendiculars(axis: tuple[float, float, float]):
    trial = (1.0, 0.0, 0.0) if abs(axis[0]) < 0.9 else (0.0, 1.0, 0.0)
    first = normalize_axis(cross(axis, trial))
    return first, cross(axis, first)


def _sphere_samples(center: tuple[float, float, float], radius: float, seed: int, count: int = 128):
    rng = random.Random(seed)
    for _ in range(count):
        z = rng.uniform(-1.0, 1.0)
        angle = rng.uniform(0.0, 2.0 * math.pi)
        ring = math.sqrt(max(0.0, 1.0 - z * z))
        yield (
            center[0] + radius * ring * math.cos(angle),
            center[1] + radius * ring * math.sin(angle),
            center[2] + radius * z,
        )


def _cylinder_bounds(
    base: tuple[float, float, float],
    axis: tuple[float, float, float],
    radius: float,
    height: float,
) -> tuple[float, float, float, float, float, float]:
    bounds = []
    for i in range(3):
        radial = radius * math.sqrt(max(0.0, 1.0 - axis[i] * axis[i]))
        start = base[i]
        end = base[i] + height * axis[i]
        bounds.extend((min(start, end) - radial, max(start, end) + radial))
    return tuple(bounds)  # type: ignore[return-value]


def _cylinder_samples(
    base: tuple[float, float, float],
    axis: tuple[float, float, float],
    radius: float,
    height: float,
    seed: int,
    count: int = 144,
):
    rng = random.Random(seed)
    first, second = _unit_perpendiculars(axis)
    for index in range(count):
        angle = rng.uniform(0.0, 2.0 * math.pi)
        if index % 3 == 0:
            rho = radius * math.sqrt(rng.random())
            axial = 0.0 if index % 6 == 0 else height
        else:
            rho = radius
            axial = rng.uniform(0.0, height)
        yield tuple(
            base[j] + axial * axis[j] + rho * (math.cos(angle) * first[j] + math.sin(angle) * second[j])
            for j in range(3)
        )


def _aabb(points):
    return (
        min(p[0] for p in points),
        min(p[1] for p in points),
        min(p[2] for p in points),
        max(p[0] for p in points),
        max(p[1] for p in points),
        max(p[2] for p in points),
    )


def _assert_displacement_bound(
    motion: MotionConfig,
    radius: float,
    points,
    widths: tuple[float, ...] = (1.0, 17.0, 90.0, 211.0, 359.0),
) -> None:
    for width in widths:
        bound = displacement_bound(motion, radius, width)
        assert bound is not None
        actual = max(
            math.dist(
                rotate_point(point, motion.origin_mm, motion.axis, 0.0),
                rotate_point(point, motion.origin_mm, motion.axis, width / 2.0),
            )
            for point in points
        )
        assert bound - actual > 1e-9, (width, actual, bound)


def _rotated_box(shape: str, rng: random.Random):
    if shape == "rotated_box":
        local = ((-1.0, -2.0, -3.0), (1.0, 2.0, 3.0))
    else:
        local = ((0.0, -0.5, -0.5), (12.0, 0.5, 0.5))
    vertices = box_vertices(*local)
    rotation_axis = normalize_axis((rng.uniform(-1, 1), rng.uniform(-1, 1), rng.uniform(-1, 1)))
    angle = rng.uniform(0.0, 360.0)
    shift = (rng.uniform(-3, 3), rng.uniform(-3, 3), rng.uniform(-3, 3))
    # Rotate about the origin with pose_matrix, then translate.
    rotation = pose_matrix(MotionConfig("revolute", (0.0, 0.0, 0.0), rotation_axis, 0, 1, "deg"), angle)
    transformed = tuple(tuple(apply_matrix(rotation, p)[j] + shift[j] for j in range(3)) for p in vertices)
    samples = (*transformed, *sampled_convex_hull(transformed, rng.randrange(1, 1_000_000)))
    return transformed, _aabb(transformed), samples


def _curved_shape(shape: str, rng: random.Random):
    if shape == "sphere":
        center = (rng.uniform(-3, 3), rng.uniform(-3, 3), rng.uniform(-3, 3))
        radius = rng.uniform(1.0, 5.0)
        bounds = (
            center[0] - radius,
            center[1] - radius,
            center[2] - radius,
            center[0] + radius,
            center[1] + radius,
            center[2] + radius,
        )
        samples = tuple(_sphere_samples(center, radius, rng.randrange(1, 1_000_000)))
        return None, bounds, samples
    base = (rng.uniform(-2, 2), rng.uniform(-2, 2), rng.uniform(-2, 2))
    shape_axis = normalize_axis((rng.uniform(-1, 1), rng.uniform(-1, 1), rng.uniform(-1, 1)))
    radius = rng.uniform(0.5, 3.0)
    height = rng.uniform(2.0, 10.0)
    bounds = _cylinder_bounds(base, shape_axis, radius, height)
    samples = tuple(_cylinder_samples(base, shape_axis, radius, height, rng.randrange(1, 1_000_000)))
    return None, bounds, samples


@pytest.mark.parametrize("shape", ["rotated_box", "elongated_bar", "sphere", "cylinder"])
def test_seeded_reach_and_displacement_bounds_cover_sampled_shapes(shape: str) -> None:
    rng = random.Random({"rotated_box": 11, "elongated_bar": 22, "sphere": 33, "cylinder": 44}[shape])
    padding = 1e-6
    for _ in range(3):
        if shape in ("rotated_box", "elongated_bar"):
            vertices, bounds, samples = _rotated_box(shape, rng)
        else:
            vertices, bounds, samples = _curved_shape(shape, rng)
        pivot = (rng.uniform(-6, 6), rng.uniform(-6, 6), rng.uniform(-6, 6))
        axis = normalize_axis((rng.uniform(-1, 1), rng.uniform(-1, 1), rng.uniform(-1, 1)))
        motion = MotionConfig("revolute", pivot, axis, 0, 1, "deg")
        fallback = enclosing_radius(bounds, pivot, axis, padding=padding)
        sampled_max = max(radial_distance(point, pivot, axis) for point in samples)
        assert fallback > sampled_max
        _assert_displacement_bound(motion, fallback, samples)
        if vertices is not None:
            tight = enclosing_radius(bounds, pivot, axis, points=vertices, padding=padding)
            assert tight <= fallback + 1e-12
            assert tight > sampled_max
            _assert_displacement_bound(motion, tight, samples)


@pytest.mark.parametrize(
    ("width", "expected"),
    [
        (60.0, 2.0 * 10.0 * math.sin(math.radians(60.0) / 4.0)),
        (180.0, 2.0 * 10.0 * math.sin(math.radians(180.0) / 4.0)),
        (270.0, 2.0 * 10.0 * math.sin(math.radians(270.0) / 4.0)),
        (360.0, 20.0),
        (400.0, 20.0),
    ],
)
def test_displacement_bound_piecewise_chord_switch(width: float, expected: float) -> None:
    motion = MotionConfig("revolute", (0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 0.0, 360.0, "deg")
    bound = displacement_bound(motion, 10.0, width)
    assert bound is not None
    close(bound, expected, 1e-12)
    # Dense rotation oracle: any pair of angles separated by at most width/2
    # cannot exceed the reported half-span chord.
    points = [(10.0, 0.0, 0.0), (0.0, 10.0, 0.0), (-10.0, 0.0, 0.0)]
    for step in range(33):
        center = width * step / 32.0
        for point in points:
            moved = rotate_point(point, motion.origin_mm, motion.axis, center)
            for half in (-width / 4.0, width / 4.0):
                other = rotate_point(point, motion.origin_mm, motion.axis, center + half)
                assert math.dist(moved, other) <= bound + 1e-9
