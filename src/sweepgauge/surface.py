"""Project tessellation samples to STEP boundaries, then measure against the other solid."""

from __future__ import annotations

import math
from typing import Any

from .errors import InputError
from .geometry.occt import _occt
from .motion import Matrix4, Point3, apply_matrix
from .viewer import _mesh


def _mid(a: Point3, b: Point3) -> Point3:
    return ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, (a[2] + b[2]) / 2)


def sample_surface(solid: Any, other: Any, pose: Matrix4, level: int) -> dict[str, Any]:
    """Return local geometry and one projected point and distance per patch."""
    api = _occt()
    mesh = _mesh(solid, [20000])
    coords = mesh["v"]
    faces = mesh["t"]
    while level and len(faces) // 3 * 4**level > 20000:
        level -= 1
    boundary = api["TopoDS_Compound"]()
    builder = api["BRep_Builder"]()
    builder.MakeCompound(boundary)
    walker = api["TopExp_Explorer"](solid, api["TopAbs_FACE"])
    while walker.More():
        builder.Add(boundary, walker.Current())
        walker.Next()
    projection = api["BRepExtrema_DistShapeShape"]()
    projection.LoadS2(boundary)
    measure = api["BRepExtrema_DistShapeShape"]()
    measure.LoadS2(other)
    vertices: list[float] = []
    triangles: list[int] = []
    indices: dict[Point3, int] = {}
    samples = []

    def corner(p: Point3) -> int:
        index = indices.get(p)
        if index is None:
            index = len(vertices) // 3
            indices[p] = index
            vertices.extend(p)
        return index

    def patch(a: Point3, b: Point3, c: Point3, depth: int) -> None:
        if depth:
            ab, bc, ca = _mid(a, b), _mid(b, c), _mid(c, a)
            for tri in ((a, ab, ca), (ab, b, bc), (ca, bc, c), (ab, bc, ca)):
                patch(*tri, depth - 1)
            return
        triangles.extend((corner(a), corner(b), corner(c)))
        center = api["gp_Pnt"](*((a[i] + b[i] + c[i]) / 3 for i in range(3)))
        projection.LoadS1(api["BRepBuilderAPI_MakeVertex"](center).Vertex())
        projection.Perform()
        if not projection.IsDone() or not projection.NbSolution():
            raise InputError("Cannot project surface sample")
        p = projection.PointOnShape2(1)
        xyz = apply_matrix(pose, (p.X(), p.Y(), p.Z()))
        measure.LoadS1(api["BRepBuilderAPI_MakeVertex"](api["gp_Pnt"](*xyz)).Vertex())
        measure.Perform()
        if not measure.IsDone() or not measure.NbSolution() or not math.isfinite(measure.Value()):
            raise InputError("Cannot measure surface sample")
        gap = 0.0 if measure.InnerSolution() else float(measure.Value())
        samples.append({"xyz_mm": xyz, "gap_mm": gap})

    for i in range(0, len(faces), 3):
        triangle: list[Point3] = [
            (coords[3 * j], coords[3 * j + 1], coords[3 * j + 2]) for j in faces[i : i + 3]
        ]
        patch(triangle[0], triangle[1], triangle[2], level)
    return dict(v=vertices, t=triangles, level=level, samples=samples)
