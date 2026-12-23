"""Open CASCADE backend. All native objects stay inside this module."""

from __future__ import annotations

import contextlib
import math
import os
import sys
from collections.abc import Callable, Iterator
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

from ..errors import BackendUnavailableError, InputError
from ..model import Config, PartRef, RawMeasurement, WitnessPoint
from ..motion import Matrix4, Point3, enclosing_radius, pose_matrix, scale
from .protocol import ImportMetadata, PreparedGeometry

OCP_DISTRIBUTION = "cadquery-ocp-novtk"
_RADIUS_PADDING_MM = 1e-6

# Adaptive Gauss integration for a common solid. `Eps` is a *relative* target
# and the returned estimate is relative; neither is the dimensional
# `volume_tolerance_mm3` classification cutoff.
VOLUME_INTEGRATION_EPS_REL = 1e-9
VOLUME_INTEGRATION_MAX_ESTIMATE = 1e-6


def available() -> bool:
    try:
        import OCP  # noqa: F401
    except Exception:
        return False
    return True


def require_available() -> None:
    if not available():
        raise BackendUnavailableError(
            "OCCT backend is unavailable; STEP operations are blocked",
            remediation=(
                f"Install {OCP_DISTRIBUTION}==8.0.1.1.0 into the project environment. "
                "Pure planning and configuration checks still work without it."
            ),
        )


def backend_version() -> str:
    try:
        return version(OCP_DISTRIBUTION)
    except PackageNotFoundError:
        return "unavailable"


@contextlib.contextmanager
def quiet_native_stdout() -> Iterator[None]:
    """Redirect fd 1 so native C-level OCCT writes cannot corrupt JSON stdout."""
    sys.stdout.flush()
    saved = os.dup(1)
    devnull = os.open(os.devnull, os.O_WRONLY)
    try:
        os.dup2(devnull, 1)
        yield
    finally:
        # POSIX stdio can buffer OCCT transfer messages until after fd 1 is restored.
        # Python's flush alone does not drain the C runtime.
        if os.name == "posix":
            import ctypes

            ctypes.CDLL(None).fflush(None)
        sys.stdout.flush()
        os.dup2(saved, 1)
        os.close(saved)
        os.close(devnull)


def _occt() -> Any:
    """Return the native API surface used by this adapter, imported lazily."""
    require_available()
    from OCP.Bnd import Bnd_Box
    from OCP.BRep import BRep_Builder, BRep_Tool
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.BRepBndLib import BRepBndLib
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex, BRepBuilderAPI_Transform
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from OCP.BRepGProp import BRepGProp
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.collections import Sequence_TCollection_AsciiString
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec
    from OCP.GProp import GProp_GProps
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.ShapeAnalysis import ShapeAnalysis_ShapeTolerance
    from OCP.STEPControl import STEPControl_AsIs, STEPControl_Reader, STEPControl_Writer
    from OCP.TopAbs import (
        TopAbs_EDGE,
        TopAbs_FACE,
        TopAbs_REVERSED,
        TopAbs_SHAPE,
        TopAbs_SOLID,
        TopAbs_VERTEX,
    )
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS, TopoDS_Compound

    return {
        "Bnd_Box": Bnd_Box,
        "BRep_Builder": BRep_Builder,
        "BRep_Tool": BRep_Tool,
        "BRepAlgoAPI_Common": BRepAlgoAPI_Common,
        "BRepBndLib": BRepBndLib,
        "BRepBuilderAPI_MakeVertex": BRepBuilderAPI_MakeVertex,
        "BRepBuilderAPI_Transform": BRepBuilderAPI_Transform,
        "BRepCheck_Analyzer": BRepCheck_Analyzer,
        "BRepExtrema_DistShapeShape": BRepExtrema_DistShapeShape,
        "BRepGProp": BRepGProp,
        "BRepMesh_IncrementalMesh": BRepMesh_IncrementalMesh,
        "GProp_GProps": GProp_GProps,
        "IFSelect_RetDone": IFSelect_RetDone,
        "STEPControl_AsIs": STEPControl_AsIs,
        "STEPControl_Reader": STEPControl_Reader,
        "STEPControl_Writer": STEPControl_Writer,
        "TopAbs_EDGE": TopAbs_EDGE,
        "TopAbs_FACE": TopAbs_FACE,
        "TopAbs_REVERSED": TopAbs_REVERSED,
        "TopAbs_SOLID": TopAbs_SOLID,
        "TopAbs_VERTEX": TopAbs_VERTEX,
        "TopAbs_SHAPE": TopAbs_SHAPE,
        "TopExp_Explorer": TopExp_Explorer,
        "TopLoc_Location": TopLoc_Location,
        "ShapeAnalysis_ShapeTolerance": ShapeAnalysis_ShapeTolerance,
        "TopoDS": TopoDS,
        "TopoDS_Compound": TopoDS_Compound,
        "Sequence_TCollection_AsciiString": Sequence_TCollection_AsciiString,
        "gp_Ax1": gp_Ax1,
        "gp_Dir": gp_Dir,
        "gp_Pnt": gp_Pnt,
        "gp_Trsf": gp_Trsf,
        "gp_Vec": gp_Vec,
    }


def _count_subshapes(shape: Any, kind: Any, OCP: Any) -> int:
    ex = OCP["TopExp_Explorer"](shape, kind)
    count = 0
    while ex.More():
        count += 1
        ex.Next()
    return count


def _polyhedral_reach_points(shape: Any, api: dict[str, Any]) -> tuple[Point3, ...] | None:
    """Exact vertices when every face is planar and every edge is a line.

    A planar-faced solid is contained in the convex hull of its vertices, and
    distance from a point to a fixed pivot is convex, so the vertex maximum is a
    conservative radius. Curved faces do not satisfy that premise and return
    None, leaving the AABB-corner fallback in force.
    """
    from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Line, GeomAbs_Plane

    try:
        for kind, cast, adaptor, expected in (
            (api["TopAbs_FACE"], api["TopoDS"].Face, BRepAdaptor_Surface, GeomAbs_Plane),
            (api["TopAbs_EDGE"], api["TopoDS"].Edge, BRepAdaptor_Curve, GeomAbs_Line),
        ):
            explorer = api["TopExp_Explorer"](shape, kind)
            while explorer.More():
                if adaptor(cast(explorer.Current())).GetType() != expected:
                    return None
                explorer.Next()
        points: dict[tuple[float, float, float], Point3] = {}
        explorer = api["TopExp_Explorer"](shape, api["TopAbs_VERTEX"])
        while explorer.More():
            p = api["BRep_Tool"].Pnt_s(api["TopoDS"].Vertex(explorer.Current()))
            key = (round(p.X(), 12), round(p.Y(), 12), round(p.Z(), 12))
            points[key] = (p.X(), p.Y(), p.Z())
            explorer.Next()
    except Exception:
        return None
    return tuple(points.values()) if points else None


def reach_points(
    api: dict[str, Any], shape: Any, meta: ImportMetadata, enabled: bool
) -> tuple[Point3, ...] | None:
    """Return exact enclosing points only for polyhedral solids and opt-in use."""
    if not enabled or meta.bound_method != "conservative_hull":
        return None
    return _polyhedral_reach_points(shape, api)


MESH_DEFLECTION_MM = 0.01
MESH_ANGULAR_DEFLECTION_RAD = 0.1
CURVED_DEFLECTION_SAFETY = 1.05


def _face_vertex_tolerance(face: Any, api: dict[str, Any]) -> float:
    max_tol = 0.0
    explorer = api["TopExp_Explorer"](face, api["TopAbs_VERTEX"])
    while explorer.More():
        value = float(api["BRep_Tool"].Tolerance_s(api["TopoDS"].Vertex(explorer.Current())))
        if not math.isfinite(value) or value < 0.0:
            raise ValueError("invalid face vertex tolerance")
        max_tol = max(max_tol, value)
        explorer.Next()
    return max_tol


def _box_corners(box: Any) -> tuple[Point3, ...]:
    if box.IsVoid() or box.IsOpen():
        raise ValueError("unbounded fallback box")
    xmin, xmax = float(box.GetXMin()), float(box.GetXMax())
    ymin, ymax = float(box.GetYMin()), float(box.GetYMax())
    zmin, zmax = float(box.GetZMin()), float(box.GetZMax())
    values = (xmin, xmax, ymin, ymax, zmin, zmax)
    if not all(math.isfinite(v) for v in values) or not (xmin <= xmax and ymin <= ymax and zmin <= zmax):
        raise ValueError("invalid fallback box")
    return tuple((x, y, z) for x in (xmin, xmax) for y in (ymin, ymax) for z in (zmin, zmax))


def _face_enclosure(api: dict[str, Any], face: Any, surface: Any) -> list[tuple[Point3, float]]:
    """Balls whose convex hull encloses the face independently of mesh quality."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAbs import (
        GeomAbs_Circle,
        GeomAbs_Cone,
        GeomAbs_Cylinder,
        GeomAbs_Line,
        GeomAbs_Plane,
        GeomAbs_Sphere,
        GeomAbs_Torus,
    )

    balls: list[tuple[Point3, float]] = []

    def add(center: Any, radius: float = 0.0) -> None:
        point = (center.X(), center.Y(), center.Z())
        if not all(math.isfinite(x) for x in (*point, radius)) or radius < 0:
            raise ValueError("invalid analytic enclosure")
        balls.append((point, radius))

    kind = surface.GetType()
    if kind == GeomAbs_Plane:
        edges = api["TopExp_Explorer"](face, api["TopAbs_EDGE"])
        while edges.More():
            curve = BRepAdaptor_Curve(api["TopoDS"].Edge(edges.Current()))
            if curve.GetType() == GeomAbs_Line:
                add(curve.Value(curve.FirstParameter()))
                add(curve.Value(curve.LastParameter()))
            elif curve.GetType() == GeomAbs_Circle:
                circle = curve.Circle()
                add(circle.Location(), circle.Radius())
            else:
                raise ValueError("unsupported trim")
            edges.Next()
    elif kind in (GeomAbs_Cylinder, GeomAbs_Cone):
        # At fixed u the generator is a line segment between the end circles.
        for v in (surface.FirstVParameter(), surface.LastVParameter()):
            p, q = surface.Value(0.0, v), surface.Value(math.pi, v)
            center = api["gp_Pnt"](*((x + y) / 2 for x, y in zip(p.Coord(), q.Coord(), strict=True)))
            add(center, p.Distance(q) / 2)
    elif kind == GeomAbs_Sphere:
        sphere = surface.Sphere()
        add(sphere.Location(), sphere.Radius())
    elif kind == GeomAbs_Torus:
        torus = surface.Torus()
        add(torus.Location(), torus.MajorRadius() + torus.MinorRadius())
    if not balls:
        raise ValueError("missing analytic enclosure")
    return balls


def curved_reach_profile(api: dict[str, Any], shape: Any) -> dict[str, Any]:
    """Mesh a curved solid once and retain per-face certified radial evidence."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Cone, GeomAbs_Cylinder, GeomAbs_Plane, GeomAbs_Sphere, GeomAbs_Torus

    profile: dict[str, Any] = {
        "method": "aabb_fallback",
        "fallback": None,
        "faces": 0,
        "face_data": (),
    }
    try:
        faces = []
        explorer = api["TopExp_Explorer"](shape, api["TopAbs_FACE"])
        while explorer.More():
            faces.append(api["TopoDS"].Face(explorer.Current()))
            explorer.Next()
        if not faces:
            profile["fallback"] = "no_faces"
            return profile
        mesh = api["BRepMesh_IncrementalMesh"](
            shape, MESH_DEFLECTION_MM, False, MESH_ANGULAR_DEFLECTION_RAD, True
        )
        is_done = getattr(mesh, "IsDone", None)
        if callable(is_done) and not is_done():
            profile["fallback"] = "triangulation_failed"
            return profile
    except Exception as exc:
        profile["fallback"] = f"triangulation_exception:{type(exc).__name__}"
        return profile

    analytic = (GeomAbs_Cylinder, GeomAbs_Cone, GeomAbs_Sphere, GeomAbs_Torus)
    face_data: list[tuple[tuple[Point3, ...], float]] = []
    enclosures: list[tuple[Point3, float]] = []
    fallback_reasons: set[str] = set()
    for face in faces:
        try:
            face_tol = float(api["BRep_Tool"].Tolerance_s(face))
            if not math.isfinite(face_tol) or face_tol < 0.0:
                raise ValueError("invalid face tolerance")
            vertex_tol = _face_vertex_tolerance(face, api)
            surface = BRepAdaptor_Surface(face)
            surface_type = surface.GetType()
            location = api["TopLoc_Location"]()
            triangulation = api["BRep_Tool"].Triangulation_s(face, location)
            if surface_type not in (GeomAbs_Plane, *analytic):
                raise ValueError("freeform surface")
            if triangulation is None or triangulation.NbNodes() < 3 or triangulation.NbTriangles() < 1:
                raise ValueError("missing triangulation")
            deflection = float(triangulation.Deflection())
            if not math.isfinite(deflection) or deflection < 0.0:
                raise ValueError("invalid triangulation deflection")
            transform = location.Transformation()
            mesh_points: list[tuple[float, float, float]] = []
            for index in range(1, triangulation.NbNodes() + 1):
                point = triangulation.Node(index).Transformed(transform)
                xyz = (float(point.X()), float(point.Y()), float(point.Z()))
                if not all(math.isfinite(v) for v in xyz):
                    raise ValueError("nonfinite mesh vertex")
                mesh_points.append(xyz)
            margin = (
                0.0
                if surface_type == GeomAbs_Plane
                else CURVED_DEFLECTION_SAFETY * deflection + face_tol + vertex_tol
            )
            enclosures.extend(_face_enclosure(api, face, surface))
            face_data.append((tuple(mesh_points), margin))
        except Exception:
            # Local optimal axis-aligned box fallback for freeform or missing mesh.
            try:
                box = api["Bnd_Box"]()
                api["BRepBndLib"].AddOptimal_s(face, box, False, True)
                box_points = _box_corners(box)
                face_tol = float(api["BRep_Tool"].Tolerance_s(face))
                vertex_tol = _face_vertex_tolerance(face, api)
                if not math.isfinite(face_tol) or face_tol < 0:
                    raise ValueError("invalid face tolerance")
                margin = face_tol + vertex_tol + _RADIUS_PADDING_MM
                face_data.append((box_points, margin))
                fallback_reasons.add("face_optimal_aabb")
            except Exception:
                profile["fallback"] = "uncertifiable_faces"
                return profile
    profile.update(
        method="curved_certified",
        fallback=",".join(sorted(fallback_reasons)) if fallback_reasons else None,
        faces=len(faces),
        face_data=tuple(face_data),
        enclosures=tuple(enclosures),
    )
    return profile


def certified_reach_radius(
    api: dict[str, Any],
    shape: Any,
    aabb_mm: tuple[float, float, float, float, float, float],
    origin: Point3,
    axis: Point3,
    *,
    profile: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Certified curved-solid radial bound around an axis line.

    The radial function ``g(x) = ||(x - o) x u||`` is convex. Its maximum over
    every mesh triangle is therefore attained at a triangle vertex. Analytic
    enclosures guard against underreported mesh deflection and curved trims.
    Unsupported faces use a local box; any missing enclosure forces the solid AABB.

    The returned ``bound_mm`` excludes the caller's global numerical padding.
    """
    rho_aabb = enclosing_radius(aabb_mm, origin, axis)
    if profile is None:
        profile = curved_reach_profile(api, shape)
    result: dict[str, Any] = {
        "bound_mm": rho_aabb,
        "method": profile["method"],
        "fallback": profile["fallback"],
        "faces": profile["faces"],
        "aabb_mm": rho_aabb,
        "max_face_margin_mm": None,
    }
    if profile["method"] != "curved_certified":
        return result
    ox, oy, oz = origin
    ux, uy, uz = axis
    max_face = -math.inf
    max_margin = 0.0
    for (x, y, z), radius in profile["enclosures"]:
        dx, dy, dz = x - ox, y - oy, z - oz
        distance = math.hypot(dy * uz - dz * uy, dz * ux - dx * uz, dx * uy - dy * ux)
        max_face = max(max_face, distance + radius)
    for points, margin in profile["face_data"]:
        radial_max = 0.0
        for x, y, z in points:
            dx, dy, dz = x - ox, y - oy, z - oz
            cx = dy * uz - dz * uy
            cy = dz * ux - dx * uz
            cz = dx * uy - dy * ux
            radial_max = max(radial_max, math.sqrt(cx * cx + cy * cy + cz * cz))
        max_face = max(max_face, radial_max + margin)
        max_margin = max(max_margin, margin)
    if not math.isfinite(max_face):
        result["method"] = "aabb_fallback"
        result["fallback"] = "nonfinite_face_bound"
        return result
    result.update(bound_mm=min(rho_aabb, max_face), max_face_margin_mm=max_margin)
    return result


def _volume(shape: Any, api: dict[str, Any]) -> float:
    props = api["GProp_GProps"]()
    estimate = float(
        api["BRepGProp"].VolumeProperties_s(shape, props, VOLUME_INTEGRATION_EPS_REL, True, False)
    )
    if not 0 <= estimate <= VOLUME_INTEGRATION_MAX_ESTIMATE:
        raise InputError("Unable to integrate closed solid volume reliably")
    return float(props.Mass())


_TOLERANCE_AGREEMENT_REL = 1e-6
_TOLERANCE_AGREEMENT_ABS = 1e-12
TOLERANCE_METHOD = (
    "ShapeAnalysis_ShapeTolerance(mode=max, TopAbs_SHAPE) cross-checked with "
    "BRep_Tool.Tolerance_s on TopoDS face/edge/vertex subshapes"
)


def _precision_error(
    part: PartRef,
    reason: str,
    *,
    tolerance: Any = None,
    allowance: Any = None,
    declared_uncertainty: Any = None,
    remediation: str | None = None,
) -> InputError:
    details: dict[str, Any] = {
        "part_id": part.id,
        "file": part.file,
        "unit": "mm",
        "reason": reason,
    }
    if tolerance is not None:
        details["model_tolerance_mm"] = tolerance
    if declared_uncertainty is not None:
        details["step_uncertainty_mm"] = declared_uncertainty
    if allowance is not None:
        details["requested_allowance_mm"] = allowance
    message = (
        f"{part.id} ({part.file}): {reason}. "
        f"Unit mm; model tolerance {tolerance!r}; STEP uncertainty {declared_uncertainty!r}; "
        f"requested numerical allowance {allowance!r}."
    )
    return InputError(
        message,
        code="PRECISION_UNSUPPORTED",
        location=part.file,
        remediation=remediation
        or (
            "check the source geometry and export settings, then provide a verified "
            "millimetre uncertainty and an adequate numerical allowance"
        ),
        details=details,
    )


def _max_topology_tolerance(shape: Any, part: PartRef, api: dict[str, Any]) -> float:
    """Maximum face/edge/vertex tolerance in mm, with an independent typed cross-check."""
    try:
        sat = float(api["ShapeAnalysis_ShapeTolerance"]().Tolerance(shape, 1, api["TopAbs_SHAPE"]))
    except Exception as exc:
        raise _precision_error(
            part,
            f"topology tolerance query failed ({type(exc).__name__})",
            remediation="re-export the solid with valid topology and a measurable tolerance",
        ) from exc
    typed = 0.0
    found = 0
    try:
        for kind, cast in (
            (api["TopAbs_FACE"], api["TopoDS"].Face),
            (api["TopAbs_EDGE"], api["TopoDS"].Edge),
            (api["TopAbs_VERTEX"], api["TopoDS"].Vertex),
        ):
            explorer = api["TopExp_Explorer"](shape, kind)
            while explorer.More():
                value = float(api["BRep_Tool"].Tolerance_s(cast(explorer.Current())))
                if not math.isfinite(value) or value <= 0:
                    raise ValueError("invalid subshape tolerance")
                typed = max(typed, value)
                found += 1
                explorer.Next()
    except Exception as exc:
        raise _precision_error(
            part,
            f"typed subshape tolerance query failed ({type(exc).__name__})",
            remediation="re-export the solid with valid face, edge and vertex topology",
        ) from exc
    if (
        found == 0
        or not (sat > 0.0)
        or not (typed > 0.0)
        or not math.isfinite(sat)
        or not math.isfinite(typed)
    ):
        raise _precision_error(
            part,
            "no finite positive topology tolerance evidence",
            tolerance=sat,
            remediation="re-export the solid with measurable subshape tolerances",
        )
    if not math.isclose(sat, typed, rel_tol=_TOLERANCE_AGREEMENT_REL, abs_tol=_TOLERANCE_AGREEMENT_ABS):
        raise _precision_error(
            part,
            "two tolerance probes disagree; precision evidence is ambiguous",
            tolerance=sat,
            declared_uncertainty=typed,
            remediation="use a STEP file whose topology tolerances are consistently declared",
        )
    return max(sat, typed)


def _step_uncertainty_mm(part: PartRef, reader: Any, api: dict[str, Any], system_unit: float) -> float | None:
    """Declared STEP length uncertainty in mm, extracted from typed model entities."""
    model = reader.StepModel()
    values: list[float] = []
    try:
        for index in range(1, model.NbEntities() + 1):
            entity = model.Entity(index)
            if not hasattr(entity, "NbUncertainty"):
                continue
            for i in range(1, entity.NbUncertainty() + 1):
                measure = entity.UncertaintyValue(i)
                if measure.ValueComponentMember().Name() != "LENGTH_MEASURE":
                    continue
                unit = measure.UnitComponent().Value()
                if (
                    unit.DynamicType().Name() != "StepBasic_SiUnitAndLengthUnit"
                    or not unit.HasPrefix()
                    or unit.Prefix().name != "StepBasic_spMilli"
                    or unit.Name().name != "StepBasic_sunMetre"
                ):
                    return None
                value = float(measure.ValueComponent()) * system_unit
                if not math.isfinite(value) or value <= 0:
                    return None
                values.append(value)
    except Exception:
        return None
    distinct = sorted(set(round(value, 18) for value in values))
    if not distinct:
        return None
    if len(distinct) > 1:
        raise _precision_error(
            part,
            "multiple conflicting STEP length uncertainty declarations",
            declared_uncertainty=distinct,
            remediation="export with a single unambiguous global length uncertainty",
        )
    return values[0]


def _enforce_precision_policy(
    moving: ImportMetadata, fixed: ImportMetadata, allowance: float
) -> dict[str, Any]:
    """Reject allowances below the documented conservative tolerance floor."""
    floors: dict[str, float] = {}
    for meta in (moving, fixed):
        part = PartRef(Path(meta.file), meta.id, meta.file, meta.sha256)
        top = meta.max_topology_tolerance_mm
        uncertainty = meta.step_uncertainty_mm
        if top is None or not math.isfinite(top) or top <= 0.0:
            raise _precision_error(
                part,
                "missing or invalid maximum topology tolerance",
                tolerance=top,
                declared_uncertainty=uncertainty,
                allowance=allowance,
            )
        if uncertainty is None or not math.isfinite(uncertainty) or uncertainty <= 0.0:
            raise _precision_error(
                part,
                "missing or invalid STEP length uncertainty declaration",
                tolerance=top,
                declared_uncertainty=uncertainty,
                allowance=allowance,
            )
        floors[meta.id] = max(top, uncertainty)
    total = floors[moving.id] + floors[fixed.id]
    if allowance < total:
        raise InputError(
            f"{moving.id} ({moving.file}) and {fixed.id} ({fixed.file}): numerical allowance "
            f"{allowance!r} mm is below the conservative two-part tolerance floor {total!r} mm. "
            "Unit mm; per-part floors " + ", ".join(f"{k}={v!r} mm" for k, v in floors.items()) + ".",
            code="PRECISION_UNSUPPORTED",
            location=f"{moving.file}, {fixed.file}",
            remediation=(
                f"set numerical_allowance_mm to at least {total!r} mm "
                "(sum of the per-part floors) or use a more accurate source model"
            ),
            details={
                "part_ids": [moving.id, fixed.id],
                "unit": "mm",
                "requested_allowance_mm": allowance,
                "per_part_floor_mm": floors,
                "minimum_admissible_allowance_mm": total,
            },
        )
    return {"per_part_floor_mm": floors, "minimum_admissible_allowance_mm": total}


def _load_part(part: PartRef, api: dict[str, Any]) -> tuple[Any, ImportMetadata]:
    reader = api["STEPControl_Reader"]()
    try:
        with quiet_native_stdout():
            status = reader.ReadFile(str(part.path))
    except Exception as exc:
        raise InputError(
            f"could not read STEP file {part.file}: {type(exc).__name__}",
            location=part.file,
            remediation="verify the file is a valid STEP export and not empty",
        ) from exc
    if status != api["IFSelect_RetDone"]:
        raise InputError(
            f"STEP reader rejected {part.file}",
            location=part.file,
            remediation="re-export the file as STEP AP203/AP214",
        )
    roots = reader.NbRootsForTransfer()
    if roots != 1:
        raise InputError(
            f"{part.file} has {roots} transfer roots; export exactly one solid in the world frame",
            location=part.file,
            remediation="export just this part as one solid from the original assembly frame",
        )
    with quiet_native_stdout():
        transferred = reader.TransferRoots()
    if transferred != 1 or reader.NbShapes() != 1:
        raise InputError(
            f"{part.file} transferred {transferred} roots into "
            f"{reader.NbShapes()} shapes; expected one solid",
            location=part.file,
            remediation="remove extra geometry and export a single solid",
        )

    length_names = api["Sequence_TCollection_AsciiString"]()
    angle_names = api["Sequence_TCollection_AsciiString"]()
    solid_names = api["Sequence_TCollection_AsciiString"]()
    reader.FileUnits(length_names, angle_names, solid_names)
    declared = tuple(length_names.Value(i).ToCString() for i in range(1, length_names.Length() + 1))
    system_unit = float(reader.SystemLengthUnit())
    mm_names = {"millimetre", "millimeter", "mm"}
    if (
        not declared
        or any(name.lower() not in mm_names for name in declared)
        or abs(system_unit - 1.0) > 1e-9
    ):
        raise InputError(
            f"{part.file} does not declare unambiguous millimetre units "
            f"(declared={list(declared)}, system_length_unit={system_unit})",
            location=part.file,
            remediation="re-export with explicit millimetre units; "
            "automatic unit conversion is intentionally disabled",
        )

    shape = reader.OneShape()
    if shape.IsNull():
        raise InputError(f"{part.file} produced a null shape", location=part.file)
    ocp = api
    solids = _count_subshapes(shape, api["TopAbs_SOLID"], ocp)
    if solids == 0:
        raise InputError(
            f"{part.file} contains no solid (face-only or wire-only input is rejected)",
            location=part.file,
            remediation="export a closed solid, not a shell, face or wire",
        )
    if solids > 1:
        raise InputError(
            f"{part.file} contains {solids} solids; v1 accepts exactly one solid per file",
            location=part.file,
            remediation="export just this part as one solid in the original assembly frame",
        )
    warnings: list[str] = []
    for kind, label in (
        (api["TopAbs_FACE"], "faces"),
        (api["TopAbs_EDGE"], "edges"),
        (api["TopAbs_VERTEX"], "vertices"),
    ):
        whole = _count_subshapes(shape, kind, ocp)
        in_solid = 0
        ex = api["TopExp_Explorer"](shape, api["TopAbs_SOLID"])
        while ex.More():
            in_solid += _count_subshapes(ex.Current(), kind, ocp)
            ex.Next()
        if whole != in_solid:
            warnings.append(f"{whole - in_solid} independent {label} outside the single solid")
    if warnings:
        raise InputError(
            f"{part.file} contains extra free geometry: " + "; ".join(warnings),
            location=part.file,
            remediation="delete leftover construction geometry before export",
        )
    if not api["BRepCheck_Analyzer"](shape).IsValid():
        raise InputError(
            f"{part.file} has invalid topology",
            location=part.file,
            remediation="repair or re-export the solid; automatic healing is not performed",
        )
    vol = _volume(shape, api)
    if not math.isfinite(vol) or vol <= 0.0:
        raise InputError(f"{part.file} has nonpositive or nonfinite solid volume", location=part.file)
    box = api["Bnd_Box"]()
    api["BRepBndLib"].Add_s(shape, box, False)
    bounds = (box.GetXMin(), box.GetYMin(), box.GetZMin(), box.GetXMax(), box.GetYMax(), box.GetZMax())
    if not all(math.isfinite(v) for v in bounds) or not (
        bounds[0] <= bounds[3] and bounds[1] <= bounds[4] and bounds[2] <= bounds[5]
    ):
        raise InputError(f"{part.file} has an invalid bounding box", location=part.file)
    tol = _max_topology_tolerance(shape, part, api)
    uncertainty = _step_uncertainty_mm(part, reader, api, system_unit)
    meta = ImportMetadata(
        id=part.id,
        file=part.file,
        sha256=part.digest,
        normalized_units="mm",
        declared_units=declared,
        system_length_unit=system_unit,
        solid_count=solids,
        volume_mm3=vol,
        aabb_mm=tuple(float(v) for v in bounds),  # type: ignore[arg-type]
        model_tolerance_mm=tol,
        warnings=tuple(warnings),
        transfer_count=transferred,
        root_count=roots,
        max_topology_tolerance_mm=tol,
        step_uncertainty_mm=uncertainty,
        tolerance_method=TOLERANCE_METHOD,
        bound_method="conservative_hull" if _polyhedral_reach_points(shape, api) else "aabb_corner",
    )
    return shape, meta


class OcctBackend:
    name = "occt"

    def __init__(self, *, tight_bounds: bool = False) -> None:
        self.tight_bounds = bool(tight_bounds)

    def prepare(self, config: Config) -> PreparedGeometry:
        api = _occt()
        moving, moving_meta = _load_part(config.moving, api)
        fixed, fixed_meta = _load_part(config.fixed, api)
        precision = _enforce_precision_policy(moving_meta, fixed_meta, config.checks.numerical_allowance_mm)
        radius: float | None = None
        points: tuple[Point3, ...] | None = None
        method = "aabb_corner"
        detail: dict[str, Any] | None = None
        if config.motion.kind == "revolute":
            padding = _RADIUS_PADDING_MM + (moving_meta.max_topology_tolerance_mm or 0.0)
            points = reach_points(api, moving, moving_meta, self.tight_bounds)
            if self.tight_bounds and points is None:
                detail = certified_reach_radius(
                    api,
                    moving,
                    moving_meta.aabb_mm,
                    config.motion.origin_mm,
                    config.motion.axis,
                )
                method = str(detail["method"])
                radius = float(detail["bound_mm"]) + padding
            else:
                radius = enclosing_radius(
                    moving_meta.aabb_mm,
                    config.motion.origin_mm,
                    config.motion.axis,
                    points=points,
                    padding=padding,
                )
                method = "conservative_hull" if points else "aabb_corner"
        native: dict[str, Any] = {
            "moving": moving,
            "fixed": fixed,
            "api": api,
            "config": config,
            "precision": precision,
            "reach_bound_method": method,
        }
        if detail is not None:
            native["reach_bound_detail"] = detail
        return PreparedGeometry(
            radius_mm=radius,
            moving=moving_meta,
            fixed=fixed_meta,
            native=native,
        )

    def _place(self, prepared: PreparedGeometry, q: float) -> Any:
        api = prepared.native["api"]
        config: Config = prepared.native["config"]
        gp_Pnt, gp_Dir, gp_Trsf, gp_Vec = api["gp_Pnt"], api["gp_Dir"], api["gp_Trsf"], api["gp_Vec"]
        gp_Ax1 = api["gp_Ax1"]
        trsf = gp_Trsf()
        if config.motion.kind == "revolute":
            ax = gp_Ax1(gp_Pnt(*config.motion.origin_mm), gp_Dir(*config.motion.axis))
            trsf.SetRotation(ax, math.radians(q))
        else:
            trsf.SetTranslation(gp_Vec(*scale(config.motion.axis, q)))
        return api["BRepBuilderAPI_Transform"](prepared.native["moving"], trsf, True).Shape()

    def measure(self, prepared: PreparedGeometry, q: float, pose_id: str) -> RawMeasurement:
        api = prepared.native["api"]
        config: Config = prepared.native["config"]
        transform = pose_matrix(config.motion, q)
        return self.query(
            api,
            lambda: self._place(prepared, q),
            prepared.native["fixed"],
            q,
            pose_id,
            transform,
            min(prepared.moving.volume_mm3, prepared.fixed.volume_mm3),
        )

    @staticmethod
    def query(
        api: Any,
        place: Callable[[], Any],
        fixed: Any,
        q: float,
        pose_id: str,
        transform: Matrix4,
        max_volume: float,
    ) -> RawMeasurement:
        """Shared solid measurements for a single axis or a placed assembly pair."""
        flags: list[str] = []
        distance: float | None = None
        inner: bool | None = None
        witness: WitnessPoint | None = None
        volume: float | None = None
        volume_estimate: float | None = None
        volume_unresolved = False
        ok = True
        error: str | None = None
        reason: str | None = None
        try:
            moved = place()
            extrema = api["BRepExtrema_DistShapeShape"](moved, fixed)
            if not extrema.IsDone() or extrema.NbSolution() < 1:
                ok, error, reason = (
                    False,
                    "DISTANCE_QUERY_FAILED",
                    "extrema query did not complete or had no solution",
                )
            else:
                value = float(extrema.Value())
                if not math.isfinite(value) or value < 0.0:
                    ok, error, reason = False, "NONFINITE_DISTANCE", "extrema returned an invalid distance"
                else:
                    distance = value
                    inner = bool(extrema.InnerSolution())
                    p1 = extrema.PointOnShape1(1)
                    p2 = extrema.PointOnShape2(1)
                    w1 = (float(p1.X()), float(p1.Y()), float(p1.Z()))
                    w2 = (float(p2.X()), float(p2.Y()), float(p2.Z()))
                    sep = math.dist(w1, w2)
                    if math.isfinite(sep) and abs(sep - value) <= max(1e-6, value * 1e-6):
                        witness = WitnessPoint(moving=w1, fixed=w2)
                    else:
                        flags.append("WITNESS_UNAVAILABLE")
        except Exception as exc:
            ok, error, reason = False, f"DISTANCE_EXCEPTION:{type(exc).__name__}", str(exc)[:200]
        try:
            if "moved" in locals():
                common = api["BRepAlgoAPI_Common"](moved, fixed)
                if not common.IsDone():
                    ok, error, reason = (
                        False,
                        "COMMON_QUERY_FAILED",
                        "boolean common operation did not complete",
                    )
                else:
                    result = common.Shape()
                    if result.IsNull():
                        volume_unresolved = True
                        flags.append("COMMON_NULL")
                    elif not api["BRepCheck_Analyzer"](result).IsValid():
                        flags.append("COMMON_INVALID_TOPOLOGY")
                        volume_unresolved = True
                    elif _count_subshapes(result, api["TopAbs_SOLID"], api) == 0:
                        if _count_subshapes(result, api["TopAbs_FACE"], api) == 0:
                            volume = 0.0
                            flags.append("COMMON_EMPTY")
                        else:
                            flags.append("COMMON_NO_SOLID")
                            volume_unresolved = True
                    else:
                        props = api["GProp_GProps"]()
                        estimate = float(
                            api["BRepGProp"].VolumeProperties_s(
                                result, props, VOLUME_INTEGRATION_EPS_REL, True, False
                            )
                        )
                        v = float(props.Mass())
                        # Some trimmed cylindrical faces return a large quadrature
                        # estimate even when the integral is stable. Require an
                        # independently converged rule AND agreement in mass.
                        if math.isfinite(estimate) and estimate > VOLUME_INTEGRATION_MAX_ESTIMATE and v > 0:
                            retry = api["GProp_GProps"]()
                            alt = float(
                                api["BRepGProp"].VolumePropertiesGK_s(
                                    result, retry, VOLUME_INTEGRATION_EPS_REL, True
                                )
                            )
                            mass = float(retry.Mass())
                            if (
                                0 <= alt <= VOLUME_INTEGRATION_MAX_ESTIMATE
                                and math.isfinite(mass)
                                and mass > 0
                                and math.isclose(mass, v, rel_tol=VOLUME_INTEGRATION_MAX_ESTIMATE)
                            ):
                                estimate = max(alt, abs(v - mass) / mass)
                                v = mass
                                flags.append("VOLUME_GK_CROSSCHECK")
                        if (
                            not math.isfinite(estimate)
                            or not 0 <= estimate <= VOLUME_INTEGRATION_MAX_ESTIMATE
                        ):
                            flags.append("VOLUME_NOT_CONVERGED")
                            volume_unresolved = True
                        elif not math.isfinite(v) or v < 0.0:
                            flags.append("NONFINITE_VOLUME")
                            volume_unresolved = True
                        elif v > max_volume + 1e-6:
                            flags.append("IMPLAUSIBLE_VOLUME")
                            volume_unresolved = True
                        else:
                            volume = v
                            volume_estimate = estimate
        except Exception as exc:
            ok, error, reason = False, f"COMMON_EXCEPTION:{type(exc).__name__}", str(exc)[:200]
            volume_unresolved = True
        if volume_unresolved and error is None:
            error = "VOLUME_UNRESOLVED"
            reason = "common-volume integration did not produce trustworthy evidence"
        return RawMeasurement(
            pose_id=pose_id,
            q=q,
            distance_mm=distance,
            common_volume_mm3=volume,
            inner_solution=inner,
            witness=witness,
            query_ok=ok,
            error_code=error,
            reason=reason,
            transform=transform,
            quality_flags=tuple(flags),
            volume_integration_estimate=volume_estimate,
            volume_unresolved=volume_unresolved,
        )

    def export_pose(self, prepared: PreparedGeometry, q: float, moving_path: Path, fixed_path: Path) -> None:
        api = prepared.native["api"]
        moving_path.parent.mkdir(parents=True, exist_ok=True)
        fixed_path.parent.mkdir(parents=True, exist_ok=True)
        moved = self._place(prepared, q)
        with quiet_native_stdout():
            for shape, path in ((moved, moving_path), (prepared.native["fixed"], fixed_path)):
                writer = api["STEPControl_Writer"]()
                if writer.Transfer(shape, api["STEPControl_AsIs"]) != api["IFSelect_RetDone"]:
                    raise InputError(f"failed to export pose STEP: {path.name}", location=str(path))
                if writer.Write(str(path)) != api["IFSelect_RetDone"]:
                    raise InputError(f"failed to write pose STEP: {path.name}", location=str(path))


def export_fixed_shift(prepared: PreparedGeometry, shift: tuple[float, float, float], path: Path) -> None:
    """Translate the fixed part in the common frame, with no joint motion."""
    api = prepared.native["api"]
    transform = api["gp_Trsf"]()
    transform.SetTranslation(api["gp_Vec"](*shift))
    shape = api["BRepBuilderAPI_Transform"](prepared.native["fixed"], transform, True).Shape()
    _write_step(path, shape)


def parallel_cylinder_radial_gap(api: dict[str, Any], first: Any, second: Any) -> float | None:
    """Signed radial separation for overlapping parallel circular cylinders only.

    Auxiliary display evidence, never an input to classification. Require a full
    cylindrical wall and two perpendicular caps on each already placed solid.
    """
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Cylinder, GeomAbs_Plane

    def cylinder(shape: Any) -> Any:
        faces = api["TopExp_Explorer"](shape, api["TopAbs_FACE"])
        wall = None
        caps = []
        while faces.More():
            surface = BRepAdaptor_Surface(api["TopoDS"].Face(faces.Current()))
            if surface.GetType() == GeomAbs_Plane:
                caps.append(surface.Plane().Axis().Direction())
            elif surface.GetType() == GeomAbs_Cylinder and wall is None:
                if abs(surface.LastUParameter() - surface.FirstUParameter() - math.tau) > 1e-9:
                    return None
                wall = surface.Cylinder()
            else:
                return None
            faces.Next()
        if wall is None or len(caps) != 2:
            return None
        return wall if all(cap.IsParallel(wall.Axis().Direction(), 1e-10) for cap in caps) else None

    try:
        a, b = cylinder(first), cylinder(second)
        if a is None or b is None or not a.Axis().IsParallel(b.Axis(), 1e-10):
            return None
        offset = api["gp_Vec"](a.Location(), b.Location())
        distance = offset.Crossed(api["gp_Vec"](a.Axis().Direction())).Magnitude()
        gap = float(distance - a.Radius() - b.Radius())
        return gap if math.isfinite(gap) and gap < 0 else None
    except (RuntimeError, ValueError):
        return None


def scale_about_anchor(
    api: dict[str, Any],
    shape: Any,
    anchor_mm: tuple[float, float, float],
    factor: float,
) -> Any:
    """Uniformly scale a solid about a zero-pose anchor using a gp_Trsf."""
    if factor == 1.0:
        return shape
    transform = api["gp_Trsf"]()
    transform.SetScale(api["gp_Pnt"](*anchor_mm), float(factor))
    return api["BRepBuilderAPI_Transform"](shape, transform, True).Shape()


def write_synthetic_step(path: Path, shape: Any) -> None:
    """Write a synthetic fixture with native stdout suppressed."""
    _write_step(path, shape)


def _write_step(path: Path, shape: Any) -> None:
    api = _occt()
    path.parent.mkdir(parents=True, exist_ok=True)
    with quiet_native_stdout():
        writer = api["STEPControl_Writer"]()
        if writer.Transfer(shape, api["STEPControl_AsIs"]) != api["IFSelect_RetDone"]:
            raise InputError("STEP transfer failed", location=path.name)
        if writer.Write(str(path)) != api["IFSelect_RetDone"]:
            raise InputError("STEP write failed", location=path.name)


def self_test() -> dict[str, Any]:
    """Minimal native self-test: box volume and a known separation."""
    try:
        api = _occt()
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox

        box = BRepPrimAPI_MakeBox(1, 2, 3).Shape()
        vol = _volume(box, api)
        from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
        from OCP.gp import gp_Trsf, gp_Vec

        t = gp_Trsf()
        t.SetTranslation(gp_Vec(4, 0, 0))
        moved = BRepBuilderAPI_Transform(box, t, True).Shape()
        extrema = api["BRepExtrema_DistShapeShape"](moved, box)
        gap = float(extrema.Value()) if extrema.IsDone() else None
        return {
            "box_volume_mm3": vol,
            "volume_ok": abs(vol - 6.0) <= 1e-9,
            "separation_mm": gap,
            "separation_ok": gap is not None and abs(gap - 3.0) <= 1e-9,
            "passed": abs(vol - 6.0) <= 1e-9 and gap is not None and abs(gap - 3.0) <= 1e-9,
        }
    except Exception as exc:
        return {"passed": False, "error": f"{type(exc).__name__}: {str(exc)[:200]}"}
