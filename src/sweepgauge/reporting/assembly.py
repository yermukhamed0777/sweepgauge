"""Portable whole-assembly viewer with exact jumps to each pair's critical sample."""

import base64
import hashlib
import json
from importlib.resources import files
from typing import Any

from ..errors import InputError
from ..mechanism import Assembly
from ..viewer import MAX_BYTES, MAX_TRIANGLES, _mesh


def render(model: Assembly, doc: dict[str, Any], solids: dict[str, Any]) -> str:
    root = files("sweepgauge").joinpath("resources")
    html = root.joinpath("assembly.html").read_text(encoding="utf8")
    script = root.joinpath("assembly.js").read_text(encoding="utf8")
    digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    pairs = [
        {
            k: p[k]
            for k in (
                "a",
                "b",
                "status",
                "evaluations",
                "critical",
                "margin_mm",
                "budget_mm",
                "target_mm",
                "intervals",
                "terms",
                "nominal_status",
            )
        }
        for p in doc["pairs"]
    ]
    steps = max(2, min(64, 256 // model.segments))
    times = {i / steps for i in range(model.segments * steps + 1)}
    times.update(p["critical"]["t"] for p in pairs)
    scene = {
        k: doc[k] for k in ("name", "status", "counts", "checks", "parts", "representative", "evaluations")
    }
    scene.update(pairs=pairs, frames=[{"t": t, "poses": model.transforms(t)} for t in sorted(times)])
    budget = [MAX_TRIANGLES]
    try:
        meshes = {k: _mesh(v, budget) for k, v in solids.items()}
        encoded = json.dumps(meshes, separators=(",", ":"), allow_nan=False)
        scene["meshes"] = meshes if len(encoded) < MAX_BYTES // 2 else {}
    except (InputError, RuntimeError, ValueError):
        # Preserve the engineering evidence even if display triangulation is unavailable.
        scene["meshes"] = {}
    scene["surface"] = doc.get("surface")
    payload = json.dumps(scene, allow_nan=False, separators=(",", ":")).replace("<", "\\u003c")
    return html.replace("@HASH@", digest).replace("@JS@", script).replace("@DATA@", payload)
