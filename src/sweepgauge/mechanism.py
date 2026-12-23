"""Synchronized joint paths in a common zero-pose STEP coordinate frame."""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, cast

from .config import (
    ID_RE,
    MAX_CONFIG_BYTES,
    MAX_COORDINATE_MM,
    _check_keys,
    _number,
    _resolve_part,
    _vector,
    parse_checks,
    parse_document,
)
from .errors import ConfigError
from .materials import (
    MaterialSpec,
    ThermalEnvironment,
    parse_material_catalogue,
    parse_thermal_environment,
    resolve_material,
)
from .model import ChecksConfig, MotionConfig, PartRef
from .motion import Matrix4, normalize_axis, pose_matrix

IDENTITY: Matrix4 = ((1.0, 0.0, 0.0, 0.0), (0.0, 1.0, 0.0, 0.0), (0.0, 0.0, 1.0, 0.0), (0.0, 0.0, 0.0, 1.0))


def compose(a: Matrix4, b: Matrix4) -> Matrix4:
    return cast(
        Matrix4, tuple(tuple(sum(a[i][k] * b[k][j] for k in range(4)) for j in range(4)) for i in range(4))
    )


@dataclass(frozen=True)
class Tolerance:
    material_mm: float = 0.0
    mount_mm: float = 0.0
    index_deg: float = 0.0


def _tolerance(raw: Any, motion: MotionConfig | None) -> Tolerance:
    keys = ("material_mm", "mount_mm", "index_deg")
    if not isinstance(raw, dict) or set(raw) != set(keys):
        raise ConfigError("Specify material_mm, mount_mm and index_deg for each part")
    values = [float(_number(raw[k], k)) for k in keys]
    if any(v < 0 or v > limit for v, limit in zip(values, (1e6, 1e6, 180), strict=True)):
        raise ConfigError("Tolerance outside supported range")
    if values[2] and (not motion or motion.kind != "revolute"):
        raise ConfigError("Only revolute joints support indexing error")
    return Tolerance(*values)


@dataclass(frozen=True)
class Link:
    part: PartRef
    parent: str | None
    motion: MotionConfig | None
    values: tuple[float, ...]
    tolerance: Tolerance = Tolerance()
    mount: tuple[float, float, float] = (0.0, 0.0, 0.0)
    material: MaterialSpec | None = None
    thermal_anchor_mm: tuple[float, float, float] = (0.0, 0.0, 0.0)

    def coordinate(self, t: float) -> float:
        if not self.values:
            return 0.0
        i = min(int(t), len(self.values) - 2)
        w = t - i
        return self.values[i] * (1 - w) + self.values[i + 1] * w


@dataclass(frozen=True)
class Assembly:
    name: str
    links: tuple[Link, ...]
    segments: int
    checks: ChecksConfig
    max_depth: int
    max_poses: int
    thermal: ThermalEnvironment | None = None

    def thermal_joint_origins(self, scales: dict[str, float]) -> dict[str, tuple[float, float, float]]:
        """Joint mount origins dilated with the parent part about its thermal anchor.

        ``o_j(T) = p_0 + s_parent(T) * (o_j - p_0)`` where ``p_0`` is the parent
        link's ``thermal_anchor_mm`` in the common zero-pose frame.
        """
        result: dict[str, tuple[float, float, float]] = {}
        anchors = {link.part.id: link.thermal_anchor_mm for link in self.links}
        for link in self.links:
            if link.motion is None or link.motion.kind != "revolute" or link.parent is None:
                continue
            parent_id = link.parent
            anchor = anchors[parent_id]
            scale = scales.get(parent_id, 1.0)
            o = link.motion.origin_mm
            result[link.part.id] = tuple(anchor[i] + scale * (o[i] - anchor[i]) for i in range(3))  # type: ignore[assignment]
        return result

    def transforms(
        self,
        t: float,
        *,
        joint_origins: dict[str, tuple[float, float, float]] | None = None,
    ) -> dict[str, Matrix4]:
        """t is a continuous waypoint index. Integer values are authored poses."""
        if not 0 <= t <= self.segments:
            raise ConfigError("Waypoint coordinate outside the assembly path")
        result: dict[str, Matrix4] = {}
        for link in self.links:
            parent = result[link.parent] if link.parent else IDENTITY
            if any(link.mount):
                x, y, z = link.mount
                parent = compose(
                    parent, ((1.0, 0.0, 0.0, x), (0.0, 1.0, 0.0, y), (0.0, 0.0, 1.0, z), IDENTITY[3])
                )
            motion = link.motion
            if motion is not None and joint_origins is not None and link.part.id in joint_origins:
                motion = replace(motion, origin_mm=joint_origins[link.part.id])
            result[link.part.id] = (
                compose(parent, pose_matrix(motion, link.coordinate(t))) if motion else parent
            )
        return result


def _joint(raw: Any) -> tuple[MotionConfig | None, tuple[float, ...]]:
    if not isinstance(raw, dict):
        raise ConfigError("Each part needs a joint mapping, including fixed parts")
    kind = raw.get("kind")
    if kind == "fixed":
        _check_keys(raw, {"kind"}, "fixed joint")
        return None, ()
    if kind not in ("revolute", "prismatic"):
        raise ConfigError("Unknown joint kind")
    unit = "deg" if kind == "revolute" else "mm"
    key = "values_" + unit
    _check_keys(raw, {"kind", "axis", key} | ({"origin_mm"} if unit == "deg" else set()), "joint")
    axis = normalize_axis(_vector(raw.get("axis"), "joint.axis"))
    origin = _vector(raw.get("origin_mm"), "joint.origin_mm") if unit == "deg" else (0.0, 0.0, 0.0)
    values = raw.get(key)
    if not isinstance(values, list) or not 2 <= len(values) <= 65:
        raise ConfigError(f"Provide 2 to 65 coordinates in {key}")
    coords = tuple(float(_number(v, key)) for v in values)
    if max(abs(v) for v in (*coords, *origin)) > 1e6 or math.hypot(*axis) < 0.999999:
        raise ConfigError("Joint coordinates or axis outside supported range")
    return MotionConfig(kind, origin, axis, coords[0], coords[-1], unit), coords


def load_assembly(path: str | Path) -> Assembly:
    p = Path(path).resolve()
    if not p.is_file() or p.stat().st_size > MAX_CONFIG_BYTES:
        raise ConfigError("Expected an assembly manifest up to 64 KiB")
    try:
        raw = parse_document(p.read_text(encoding="utf8"))
    except (UnicodeError, RecursionError) as exc:
        raise ConfigError("Invalid assembly document") from exc
    _check_keys(
        raw,
        {
            "schema_version",
            "name",
            "units",
            "parts",
            "checks",
            "sampling",
            "tolerances",
            "materials",
            "thermal",
        },
        "assembly",
    )
    if _number(raw.get("schema_version"), "schema_version", integer=True) != 2 or raw.get("units") != "mm":
        raise ConfigError("Assembly manifests require schema_version 2 and units mm")
    name = raw.get("name")
    if not isinstance(name, str) or not ID_RE.fullmatch(name):
        raise ConfigError("Use an identifier for the assembly name")
    checks = parse_checks(raw.get("checks"), allow_clearance_alias=True)
    catalogue = parse_material_catalogue(raw["materials"]) if "materials" in raw else {}
    thermal = parse_thermal_environment(raw["thermal"]) if "thermal" in raw else None
    sampling = raw.get("sampling")
    if not isinstance(sampling, dict):
        raise ConfigError("Missing assembly sampling limits")
    _check_keys(sampling, {"max_depth", "max_poses_per_pair"}, "sampling")
    depth = int(_number(sampling.get("max_depth"), "max_depth", integer=True))
    budget = int(_number(sampling.get("max_poses_per_pair"), "max_poses_per_pair", integer=True))
    parts = raw.get("parts")
    if not isinstance(parts, list) or not 2 <= len(parts) <= 32:
        raise ConfigError("Provide 2 to 32 assembly parts")
    bounds = raw.get("tolerances", {})
    if not isinstance(bounds, dict) or ("tolerances" in raw and len(bounds) != len(parts)):
        raise ConfigError("Supply tolerances for exactly the assembly parts")
    pending: dict[str, Link] = {}
    lengths = set()
    for item in parts:
        if not isinstance(item, dict):
            raise ConfigError("Each part must be a mapping")
        _check_keys(item, {"id", "parent", "file", "joint", "material", "thermal_anchor_mm"}, "part")
        ident = item.get("id")
        if (
            not isinstance(ident, str)
            or not ID_RE.fullmatch(ident)
            or ident.lower() in {x.lower() for x in pending}
        ):
            raise ConfigError("Invalid or duplicate part identifier")
        parent = item.get("parent")
        if parent is not None and (not isinstance(parent, str) or not ID_RE.fullmatch(parent)):
            raise ConfigError("Invalid parent identifier")
        motion, values = _joint(item.get("joint"))
        if values:
            lengths.add(len(values))
        material = None
        if "material" in item:
            material = resolve_material(
                item.get("material"),
                catalogue,
                fallback_key=f"{ident}_inline",
                location=f"parts.{ident}.material",
            )
        anchor = (0.0, 0.0, 0.0)
        if "thermal_anchor_mm" in item:
            anchor = _vector(item.get("thermal_anchor_mm"), f"parts.{ident}.thermal_anchor_mm")
            if any(abs(c) > MAX_COORDINATE_MM for c in anchor):
                raise ConfigError(
                    "thermal_anchor_mm exceeds the supported coordinate magnitude",
                    location=f"parts.{ident}.thermal_anchor_mm",
                )
        source, filename, digest = _resolve_part(item.get("file"), p.parent, ident)
        ref = PartRef(source, ident, filename, digest)
        pending[ident] = Link(
            ref,
            parent,
            motion,
            values,
            _tolerance(bounds.get(ident), motion) if bounds else Tolerance(),
            material=material,
            thermal_anchor_mm=anchor,
        )
    if len(lengths) > 1:
        raise ConfigError("All moving joints must have the same number of waypoints")
    segments = next(iter(lengths), 2) - 1
    count = len(parts) * (len(parts) - 1) // 2
    if not 0 <= depth <= 16 or not 2 * segments + 1 <= budget <= 4097 or budget * count > 100000:
        raise ConfigError("Use depth 0..16, 2*segments+1..4097 poses per pair and at most 100000 total")
    if thermal is not None:
        missing = [link.part.id for link in pending.values() if link.material is None]
        if missing:
            raise ConfigError(
                "thermal analysis requires a material for every part; missing: " + ", ".join(sorted(missing)),
                location="parts",
            )
    ordered: dict[str, Link] = {}
    while pending:
        ready = [k for k, v in pending.items() if v.parent is None or v.parent in ordered]
        if not ready:
            raise ConfigError("Unknown parent or cycle in assembly")
        for k in ready:
            ordered[k] = pending.pop(k)
    return Assembly(name, tuple(ordered.values()), segments, checks, depth, budget, thermal)
