"""Geometry-independent kinematics with explicit unit conventions.

Vectors are columns. The serialized 4x4 transform is row-major and applies as
p' = M @ [x, y, z, 1]^T. Angles are degrees at the public boundary, radians
only inside trig and the OCCT rotation call.
"""

from __future__ import annotations

from fractions import Fraction
from math import cos, radians, sin, sqrt

from .errors import ConfigError
from .model import MotionConfig

MIN_AXIS_NORM = 1e-12
Point3 = tuple[float, float, float]
Matrix4 = tuple[tuple[float, float, float, float], ...]


def cross(a: Point3, b: Point3) -> Point3:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def dot(a: Point3, b: Point3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def sub(a: Point3, b: Point3) -> Point3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def add(a: Point3, b: Point3) -> Point3:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def scale(a: Point3, k: float) -> Point3:
    return (a[0] * k, a[1] * k, a[2] * k)


def norm(a: Point3) -> float:
    return sqrt(dot(a, a))


def normalize_axis(values: tuple[float, float, float]) -> Point3:
    n = norm(values)
    if n < MIN_AXIS_NORM or not (n < float("inf")):
        raise ConfigError(
            "axis norm is zero or numerically tiny",
            location="motion.axis",
            remediation="provide a finite direction vector with norm >= 1e-12",
        )
    return (values[0] / n, values[1] / n, values[2] / n)


def rotate_point(p: Point3, origin: Point3, u: Point3, q_deg: float) -> Point3:
    """Rodrigues rotation of p about the line through origin along u."""
    v = sub(p, origin)
    c = cos(radians(q_deg))
    s = sin(radians(q_deg))
    # p' = o + v c + (u x v) s + u (u.v) (1 - c)
    term = add(add(scale(v, c), scale(cross(u, v), s)), scale(u, dot(u, v) * (1.0 - c)))
    return add(origin, term)


def translate_point(p: Point3, u: Point3, q_mm: float) -> Point3:
    return add(p, scale(u, q_mm))


def rotation_matrix(u: Point3, q_deg: float) -> tuple[Point3, Point3, Point3]:
    c = cos(radians(q_deg))
    s = sin(radians(q_deg))
    ux, uy, uz = u
    ic = 1.0 - c
    return (
        (c + ux * ux * ic, ux * uy * ic - uz * s, ux * uz * ic + uy * s),
        (uy * ux * ic + uz * s, c + uy * uy * ic, uy * uz * ic - ux * s),
        (uz * ux * ic - uy * s, uz * uy * ic + ux * s, c + uz * uz * ic),
    )


def pose_matrix(motion: MotionConfig, q: float) -> Matrix4:
    """Absolute transform from the immutable q=0 geometry to pose q."""
    if motion.kind == "revolute":
        r = rotation_matrix(motion.axis, q)
        o = motion.origin_mm
        ro = tuple(sum(r[i][j] * o[j] for j in range(3)) for i in range(3))
        t = tuple(o[i] - ro[i] for i in range(3))
    else:
        r = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
        t = scale(motion.axis, q)
    rows = (*tuple((r[i][0], r[i][1], r[i][2], t[i]) for i in range(3)), (0.0, 0.0, 0.0, 1.0))
    return rows


def apply_matrix(m: Matrix4, p: Point3) -> Point3:
    return tuple(sum(m[i][j] * p[j] for j in range(3)) + m[i][3] for i in range(3))  # type: ignore[return-value]


def pose_key(q: float) -> Fraction:
    """Exact binary rational key so dyadic midpoints never collide or duplicate."""
    return Fraction(q)


def enclosing_radius(
    bounds: tuple[float, float, float, float, float, float],
    origin: Point3,
    u: Point3,
    *,
    points: tuple[Point3, ...] | None = None,
    padding: float = 0.0,
) -> float:
    """Conservative enclosing radius around an axis through ``origin``.

    The AABB encloses the solid and the norm of a cross product is convex on a
    convex box, so the corner maximum bounds every point of the solid. Callers
    may supply exact enclosing points instead (for example polyhedral vertices
    whose convex hull contains the solid). The smaller result is still a bound,
    and ``padding`` covers kernel tolerance and numerical slack.
    """
    xmin, ymin, zmin, xmax, ymax, zmax = bounds
    corner = 0.0
    for x in (xmin, xmax):
        for y in (ymin, ymax):
            for z in (zmin, zmax):
                corner = max(corner, norm(cross(sub((x, y, z), origin), u)))
    if points:
        exact = max(norm(cross(sub(p, origin), u)) for p in points)
        return min(corner, exact) + padding
    return corner + padding


def displacement_bound(motion: MotionConfig, radius_mm: float | None, width: float) -> float | None:
    """Largest movement of any point from the midpoint across an interval.

    `width` is in the motion coordinate unit (degrees for revolute, mm for
    prismatic). Returns None when a revolute radius is unavailable.
    """
    if motion.kind == "prismatic":
        return abs(width) / 2.0
    if radius_mm is None:
        return None
    w = radians(abs(width))
    # The greatest chord over any angular deviation up to the half-span
    # alpha = w/2 occurs at min(alpha, pi). For widths beyond one full turn
    # the diameter 2*R is the exact worst-case chord.
    if w >= 2.0 * 3.141592653589793:
        return 2.0 * radius_mm
    return 2.0 * radius_mm * sin(w / 4.0)
