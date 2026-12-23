"""XDE multi-solid STEP assembly import.

Native objects stay inside this module. The importer walks XDE occurrence labels,
bakes every hierarchical placement into world-frame single-solid STEP files and
writes a fixed-joint starter manifest that can be loaded immediately.

OCCT 8.0 pybind quirks handled below (probed against 8.0.1.1.0):

* ``TDocStd_Document`` needs a ``TCollection_ExtendedString`` storage format.
* ``Sequence_TDF_Label.Value`` is 1-based; ``Value(0)`` raises ``Standard_OutOfRange``.
* ``TDF_Label.FindAttribute`` faults natively when the attribute is absent, so
  name reads are guarded with ``IsAttribute`` first.
* ``TDF_Label`` has no string ``EntryDumpToString`` binding here; stable label
  entries come from ``TDF_Tool.Entry_s`` writing a ``TCollection_AsciiString``.
* ``GetShape_s(component)`` carries only that component's own location, not its
  ancestors, so parent locations are composed explicitly with ``Multiplied``.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any

import yaml

from ..config import ID_RE
from ..errors import InputError, OutputError
from ..model import PartRef
from . import occt

_MM_NAMES = {"millimetre", "millimeter", "mm"}
_UNAUTHORIZED = re.compile(r"[^A-Za-z0-9_-]+")


def _api() -> dict[str, Any]:
    """Native API surface: shared OCCT helpers plus XCAF document bindings."""
    from OCP.collections import Sequence_TCollection_AsciiString, Sequence_TDF_Label
    from OCP.STEPCAFControl import STEPCAFControl_Reader
    from OCP.TCollection import TCollection_AsciiString, TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDF import TDF_Label, TDF_Tool
    from OCP.TDocStd import TDocStd_Document
    from OCP.XCAFDoc import XCAFDoc_DocumentTool

    surface = dict(occt._occt())
    surface.update(
        {
            "TCollection_AsciiString": TCollection_AsciiString,
            "TCollection_ExtendedString": TCollection_ExtendedString,
            "STEPCAFControl_Reader": STEPCAFControl_Reader,
            "TDF_Label": TDF_Label,
            "TDF_Tool": TDF_Tool,
            "TDataStd_Name": TDataStd_Name,
            "TDocStd_Document": TDocStd_Document,
            "Sequence_TCollection_AsciiString": Sequence_TCollection_AsciiString,
            "Sequence_TDF_Label": Sequence_TDF_Label,
            "XCAFDoc_DocumentTool": XCAFDoc_DocumentTool,
        }
    )
    return surface


def _unique_id(raw: str, used: set[str]) -> str:
    """Deterministic, case-insensitively unique identifier from an XDE name."""
    base = _UNAUTHORIZED.sub("_", raw.strip()).strip("_") or "Part"
    if not base[0].isalpha():
        base = "P" + base
    base = base[:64].rstrip("_") or "Part"
    if not ID_RE.fullmatch(base):
        base = "Part"
    candidate, suffix = base, 2
    while candidate.lower() in used:
        tail = f"_{suffix}"
        candidate = base[: 64 - len(tail)].rstrip("_") + tail
        suffix += 1
    used.add(candidate.lower())
    return candidate


def _label_name(api: dict[str, Any], label: Any) -> str:
    name = api["TDataStd_Name"]
    guid = name.GetID_s()
    if not label.IsAttribute(guid):
        return ""
    attribute = name()
    if not label.FindAttribute(guid, attribute):
        return ""
    return str(attribute.Get().ToExtString())


def _label_entry(api: dict[str, Any], label: Any) -> str:
    entry = api["TCollection_AsciiString"]()
    api["TDF_Tool"].Entry_s(label, entry)
    return str(entry.ToCString()) or "label"


def _units(api: dict[str, Any], reader: Any, location: str) -> tuple[tuple[str, ...], float]:
    raw = reader.Reader()
    names = api["Sequence_TCollection_AsciiString"]()
    angles = api["Sequence_TCollection_AsciiString"]()
    solids = api["Sequence_TCollection_AsciiString"]()
    raw.FileUnits(names, angles, solids)
    declared = tuple(names.Value(i).ToCString() for i in range(1, names.Length() + 1))
    system = float(raw.SystemLengthUnit())
    if (
        not declared
        or any(name.lower() not in _MM_NAMES for name in declared)
        or not math.isfinite(system)
        or abs(system - 1.0) > 1e-9
    ):
        raise InputError(
            f"{location} does not declare unambiguous millimetre units "
            f"(declared={list(declared)}, system_length_unit={system})",
            location=location,
            remediation="re-export the assembly with explicit millimetre units; "
            "automatic unit conversion is intentionally disabled",
        )
    return declared, system


def _read_document(path: Path) -> tuple[dict[str, Any], Any, Any, Any, tuple[str, ...], float]:
    api = _api()
    reader = api["STEPCAFControl_Reader"]()
    reader.SetNameMode(True)
    try:
        with occt.quiet_native_stdout():
            status = reader.ReadFile(str(path))
    except Exception as exc:
        raise InputError(
            f"could not read STEP assembly {path.name}: {type(exc).__name__}",
            location=path.name,
            remediation="verify the file is a complete STEP AP203/AP214/AP242 export",
        ) from exc
    if status != api["IFSelect_RetDone"]:
        raise InputError(
            f"STEP reader rejected {path.name}",
            location=path.name,
            remediation="re-export the assembly as STEP AP203/AP214/AP242",
        )
    try:
        declared, system = _units(api, reader, path.name)
    except InputError:
        raise
    except Exception as exc:
        raise InputError(
            f"could not inspect units of {path.name}: {type(exc).__name__}",
            location=path.name,
            remediation="re-export the assembly with explicit millimetre units",
        ) from exc
    document = api["TDocStd_Document"](api["TCollection_ExtendedString"]("binXCAF"))
    try:
        with occt.quiet_native_stdout():
            transferred = reader.Transfer(document)
    except Exception as exc:
        raise InputError(
            f"XDE transfer failed for {path.name}: {type(exc).__name__}",
            location=path.name,
            remediation="re-export with a flat AP242 product structure",
        ) from exc
    if not transferred:
        raise InputError(
            f"XDE could not transfer {path.name} into an assembly document",
            location=path.name,
            remediation="verify the file contains an assembly product structure",
        )
    tool = api["XCAFDoc_DocumentTool"].ShapeTool_s(document.Main())
    return api, tool, reader, document, declared, system


def _check_stray(api: dict[str, Any], shape: Any, context: str) -> None:
    """Fail closed on faces/edges that are not part of a solid."""
    for kind, label in (
        (api["TopAbs_FACE"], "faces"),
        (api["TopAbs_EDGE"], "edges"),
        (api["TopAbs_VERTEX"], "vertices"),
    ):
        whole = occt._count_subshapes(shape, kind, api)
        inside = 0
        explorer = api["TopExp_Explorer"](shape, api["TopAbs_SOLID"])
        while explorer.More():
            inside += occt._count_subshapes(explorer.Current(), kind, api)
            explorer.Next()
        if whole != inside:
            raise InputError(
                f"XDE assembly contains {whole - inside} free {label} outside solids at {context}",
                location=context,
                remediation="remove construction points, faces, wires or shells before export",
            )


def _occurrences(api: dict[str, Any], tool: Any) -> list[dict[str, Any]]:
    """Walk free labels recursively and bake ancestor placements into each solid."""
    found: list[dict[str, Any]] = []

    def visit(label: Any, parent: Any, path: tuple[str, ...]) -> None:
        name = _label_name(api, label) or _label_entry(api, label)
        here = (*path, name)
        if tool.IsAssembly_s(label):
            components = api["Sequence_TDF_Label"]()
            if not tool.GetComponents_s(label, components) or not components.Length():
                raise InputError(
                    "Empty XDE assembly",
                    location="/".join(here),
                    remediation="resolve missing components and export the solids again",
                )
            for i in range(1, components.Length() + 1):
                component = components.Value(i)
                referred = api["TDF_Label"]()
                if not tool.GetReferredShape_s(component, referred):
                    raise InputError(
                        f"XDE component {_label_entry(api, component)} has no referred shape",
                        location=_label_entry(api, component),
                        remediation="re-export the assembly with resolved product references",
                    )
                location = parent.Multiplied(tool.GetLocation_s(component))
                instance = _label_name(api, component) or _label_entry(api, component)
                visit(referred, location, (*here, instance))
            return
        if tool.IsReference_s(label):
            referred = api["TDF_Label"]()
            if tool.GetReferredShape_s(label, referred):
                visit(referred, parent, here)
                return
        shape = tool.GetShape_s(label)
        if shape.IsNull():
            raise InputError("Missing XDE shape", location="/".join(here))
        _check_stray(api, shape, "/".join(here))
        explorer = api["TopExp_Explorer"](shape, api["TopAbs_SOLID"])
        solids = []
        while explorer.More():
            solids.append(api["TopoDS"].Solid(explorer.Current()))
            explorer.Next()
        if not solids:
            raise InputError("XDE component contains no solid", location="/".join(here))
        for index, solid in enumerate(solids, 1):
            located = api["BRepBuilderAPI_Transform"](solid, parent.Transformation(), True).Shape()
            occurrence_name = name if len(solids) == 1 else f"{name}_{index}"
            found.append(
                {
                    "shape": located,
                    "label": _label_entry(api, label),
                    "path": here,
                    "name": occurrence_name,
                }
            )

    free = api["Sequence_TDF_Label"]()
    tool.GetFreeShapes(free)
    for i in range(1, free.Length() + 1):
        visit(free.Value(i), api["TopLoc_Location"](), ())
    return found


def _manifest(name: str, ids: list[str], allowance: float) -> dict[str, Any]:
    return {
        "schema_version": 2,
        "name": name,
        "units": "mm",
        "parts": [
            {"id": ident, "parent": None, "file": f"parts/{ident}.step", "joint": {"kind": "fixed"}}
            for ident in ids
        ],
        "sampling": {"max_depth": 8, "max_poses_per_pair": 257},
        "checks": {
            "required_gap_mm": 0.1,
            "numerical_allowance_mm": allowance,
            "contact_band_mm": allowance,
            "volume_tolerance_mm3": 1e-9,
        },
    }


def import_assembly(
    path: str | Path,
    out: str | Path,
    *,
    name: str | None = None,
) -> dict[str, Any]:
    """Import one multi-solid STEP assembly into a new v2 study directory."""
    source = Path(path).resolve()
    if not source.is_file():
        raise InputError("Expected an XDE STEP assembly file", location=str(source))
    sha256 = hashlib.sha256(source.read_bytes()).hexdigest()
    destination = Path(out).absolute()
    destination_empty = False
    if destination.exists() or destination.is_symlink():
        if destination.is_symlink() or not destination.is_dir() or any(destination.iterdir()):
            raise OutputError(
                "output directory exists and is not empty",
                location=str(destination),
                remediation="choose a new directory",
            )
        destination_empty = True
    destination.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".sweepgauge-import-", dir=destination.parent))
    try:
        api, tool, _reader, _document, declared, system = _read_document(source)
        try:
            occurrences = _occurrences(api, tool)
        except InputError:
            raise
        except Exception as exc:
            raise InputError(
                f"could not traverse XDE assembly structure in {source.name}: {type(exc).__name__}",
                location=source.name,
                remediation="re-export the assembly with resolved product references",
            ) from exc
        if not 2 <= len(occurrences) <= 32:
            raise InputError(
                f"XDE assembly has {len(occurrences)} solid occurrences; v2 accepts 2 to 32",
                location=source.name,
                remediation="export between 2 and 32 placed solids",
            )
        used: set[str] = set()
        identities = [_unique_id(item["name"], used) for item in occurrences]
        records: list[dict[str, Any]] = []
        floors: list[float] = []
        for item, ident in zip(occurrences, identities, strict=True):
            relative = f"parts/{ident}.step"
            target = staging / relative
            occt._write_step(target, item["shape"])
            digest = hashlib.sha256(target.read_bytes()).hexdigest()
            reference = PartRef(target, ident, relative, digest)
            _solid, meta = occt._load_part(reference, api)
            floor = max(meta.max_topology_tolerance_mm or 0.0, meta.step_uncertainty_mm or 0.0)
            if not math.isfinite(floor) or floor <= 0:
                raise InputError(f"{ident} has no usable precision evidence", location=relative)
            floors.append(floor)
            records.append(
                {
                    "id": ident,
                    "xde_label": item["label"],
                    "xde_path": list(item["path"]),
                    "file": relative,
                    "sha256": digest,
                    "volume_mm3": meta.volume_mm3,
                    "aabb_mm": list(meta.aabb_mm),
                    "max_topology_tolerance_mm": meta.max_topology_tolerance_mm,
                    "step_uncertainty_mm": meta.step_uncertainty_mm,
                    "warnings": list(meta.warnings),
                }
            )
        pair_floor = math.fsum(sorted(floors, reverse=True)[:2])
        allowance = max(pair_floor, 1e-6)
        assembly_name = _unique_id(name or source.stem, set())
        manifest_path = staging / "check.yaml"
        manifest = _manifest(assembly_name, identities, allowance)
        manifest_path.write_text(yaml.safe_dump(manifest, sort_keys=False), encoding="utf8")
        from ..mechanism import load_assembly

        load_assembly(manifest_path)  # self-check: the starter manifest must load immediately
        report = {
            "schema_version": 1,
            "status": "OK",
            "command": "import-assembly",
            "name": assembly_name,
            "input": {
                "file": source.name,
                "sha256": sha256,
                "declared_units": list(declared),
                "system_length_unit": system,
                "solid_occurrences": len(occurrences),
                "xde_method": "STEPCAFControl_Reader + XCAFDoc_ShapeTool",
            },
            "parts": records,
            "checks": manifest["checks"],
            "files": ["check.yaml", "import.json", *[r["file"] for r in records]],
            "notes": [
                "All occurrences are imported as fixed parts in the world frame.",
                "Author revolute/prismatic axes and waypoints in check.yaml before sweeping.",
                f"numerical_allowance_mm covers the worst-case pair floor {pair_floor:g} mm.",
            ],
        }
        (staging / "import.json").write_text(
            json.dumps(report, indent=2, ensure_ascii=True, allow_nan=False) + "\n", encoding="utf8"
        )
        if destination_empty:
            destination.rmdir()
        os.replace(staging, destination)
        return report
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
