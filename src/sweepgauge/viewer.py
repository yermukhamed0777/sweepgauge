"""Generate a portable measured-pose review. The check command remains the engineering gate."""

from __future__ import annotations

import base64
import hashlib
import json
import math
from importlib.resources import files
from pathlib import Path
from typing import Any

from .analysis import TOOL_VERSION
from .errors import InputError, OutputError
from .geometry.occt import OcctBackend, backend_version
from .model import Config, classify_measurement, sanitize

MAX_TRIANGLES = 350_000
MAX_BYTES = 48 * 1024 * 1024


def _mesh(shape: Any, budget: list[int]) -> dict[str, Any]:
    from OCP.Bnd import Bnd_Box
    from OCP.BRep import BRep_Tool
    from OCP.BRepBndLib import BRepBndLib
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS

    box = Bnd_Box()
    BRepBndLib.Add_s(shape, box, False)
    tolerance = max(math.sqrt(box.SquareExtent()) / 2400, 1e-7)
    mesh = BRepMesh_IncrementalMesh(shape, tolerance, False, 0.14, False)
    if not mesh.IsDone():
        raise InputError("Display tessellation failed")
    explorer = TopExp_Explorer(shape, TopAbs_FACE)
    vertices: list[float] = []
    triangles: list[int] = []
    while explorer.More():
        face = TopoDS.Face(explorer.Current())
        loc = TopLoc_Location()
        poly = BRep_Tool.Triangulation_s(face, loc)
        if poly is None or not poly.NbTriangles():
            raise InputError("A STEP face has no display triangles")
        budget[0] -= poly.NbTriangles()
        if budget[0] < 0:
            raise InputError(
                "Viewer exceeds 350000 triangles. Reduce the number of frames or simplify the solids."
            )
        base = len(vertices) // 3 - 1
        transform = loc.Transformation()
        for i in range(1, poly.NbNodes() + 1):
            p = poly.Node(i).Transformed(transform)
            vertices.extend((p.X(), p.Y(), p.Z()))
        reverse = face.Orientation() == TopAbs_REVERSED
        for i in range(1, poly.NbTriangles() + 1):
            a, b, c = poly.Triangle(i).Get()
            triangles.extend((base + a, base + c, base + b) if reverse else (base + a, base + b, base + c))
        explorer.Next()
    if not triangles or not all(map(math.isfinite, vertices)):
        raise InputError("No finite display geometry")
    return {"v": vertices, "t": triangles, "deflection_mm": tolerance}


def build_scene(config: Config, compare: Config | None = None, frames: int = 65) -> dict[str, Any]:
    """Measure every displayed frame. Never infer a gap from a mesh or interpolation."""
    if type(frames) is not int or not 3 <= frames <= 361:
        raise InputError("Choose 3 to 361 measured frames")
    if compare and (config.motion != compare.motion or config.checks != compare.checks):
        raise InputError("Comparison requires identical motion, world pivot, travel and clearance policy")
    backend = OcctBackend()
    budget = [MAX_TRIANGLES]
    motion = config.motion
    qs = [motion.start + motion.span * i / (frames - 1) for i in range(frames)]
    qs[-1] = motion.end
    if len(set(qs)) != frames:
        raise InputError("Frame spacing is too small for distinct coordinates")
    cases = []
    for cfg in [config, compare] if compare else [config]:
        assert cfg is not None
        for part in (cfg.moving, cfg.fixed):
            if hashlib.sha256(part.path.read_bytes()).hexdigest() != part.digest:
                raise InputError(f"Input changed after validation: {part.file}")
        prepared = backend.prepare(cfg)
        raw = [
            classify_measurement(backend.measure(prepared, q, f"v{i:04d}"), cfg.checks)
            for i, q in enumerate(qs)
        ]
        # Re-load for display work. Meshing must never influence the measurement kernel.
        display = backend.prepare(cfg)
        samples = []
        for m in raw:
            row = m.normalized()
            row["q_unit"] = motion.coordinate_unit
            if m.geometry_state == "OVERLAP":
                common = display.native["api"]["BRepAlgoAPI_Common"](
                    backend._place(display, m.q), display.native["fixed"]
                )
                if not common.IsDone() or common.Shape().IsNull():
                    raise InputError("Cannot reconstruct the overlap display")
                row["intersection"] = _mesh(common.Shape(), budget)
            samples.append(row)
        for part in (cfg.moving, cfg.fixed):
            if hashlib.sha256(part.path.read_bytes()).hexdigest() != part.digest:
                raise InputError(f"Input changed during measurement: {part.file}")
        cases.append(
            {
                "name": cfg.name,
                "inputs": sanitize({"moving": prepared.moving, "fixed": prepared.fixed}),
                "moving": _mesh(display.native["moving"], budget),
                "fixed": _mesh(display.native["fixed"], budget),
                "samples": samples,
            }
        )
    return {
        "version": TOOL_VERSION,
        "kernel": backend_version(),
        "motion": motion.normalized(),
        "checks": config.normalized()["checks"],
        "cases": cases,
        "frames": frames,
        "triangles": MAX_TRIANGLES - budget[0],
    }


def render_scene(scene: dict[str, Any]) -> str:
    root = files("sweepgauge").joinpath("resources")
    html, css, js = [
        root.joinpath("viewer." + ext).read_text(encoding="utf8") for ext in ("html", "css", "js")
    ]
    payload = json.dumps(scene, allow_nan=False, ensure_ascii=True, separators=(",", ":")).replace(
        "<", "\\u003c"
    )
    digest = base64.b64encode(hashlib.sha256(js.encode()).digest()).decode()
    result = (
        html.replace("@HASH@", digest).replace("@CSS@", css).replace("@JS@", js).replace("@DATA@", payload)
    )
    if len(result.encode()) > MAX_BYTES:
        raise InputError("Viewer exceeds 48 MiB. Reduce frames or model complexity.")
    return result


def write_viewer(
    config: Config, output: Path, compare: Config | None = None, frames: int = 65
) -> dict[str, Any]:
    """Write one offline file, refusing overwrite. Success indicates export only."""
    if output.suffix.lower() != ".html" or output.exists() or output.is_symlink():
        raise OutputError("Choose a new .html output file")
    scene = build_scene(config, compare, frames)
    data = render_scene(scene).encode()
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        with output.open("xb") as stream:
            stream.write(data)
    except OSError as exc:
        raise OutputError("Could not write viewer. Choose a new writable HTML file.") from exc
    return {
        "status": "OK",
        "file": output.name,
        "frames": frames,
        "triangles": scene["triangles"],
        "cases": [
            {
                "name": c["name"],
                "overlap_frames": sum(s["geometry_state"] == "OVERLAP" for s in c["samples"]),
                "below_frames": sum(s["threshold_state"] == "BELOW" for s in c["samples"]),
            }
            for c in scene["cases"]
        ],
    }
