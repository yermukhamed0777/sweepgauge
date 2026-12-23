"""Strict, dependency-injectable configuration parsing.

YAML uses a restricted loader (no aliases, no merge keys, no unsafe tags, no
non-string keys, bounded depth/documents). JSON uses a pairs hook to reject
duplicates and rejects NaN/Infinity. The same validator then runs on the
resulting object so both formats normalize identically.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
from pathlib import Path, PureWindowsPath
from typing import Any

import yaml

from .errors import ConfigError
from .model import ChecksConfig, Config, MotionConfig, PartRef, SamplingConfig
from .motion import normalize_axis

MAX_CONFIG_BYTES = 64 * 1024
MAX_CONFIG_DEPTH = 16
MAX_CAD_BYTES = 64 * 1024 * 1024
MAX_COORDINATE_MM = 1e6
MAX_TRAVEL = 1e6
ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")

ROOT_KEYS = {"schema_version", "name", "units", "moving", "fixed", "motion", "sampling", "checks"}
PART_KEYS = {"id", "file"}
CHECK_KEYS = {
    "required_gap_mm",
    "numerical_allowance_mm",
    "contact_band_mm",
    "volume_tolerance_mm3",
}
ASSEMBLY_CHECK_KEYS = CHECK_KEYS | {"min_clearance_mm"}
MOTION_COMMON = {"kind", "axis"}
MOTION_REV = MOTION_COMMON | {"origin_mm", "start_deg", "end_deg"}
MOTION_PRIS = MOTION_COMMON | {"start_mm", "end_mm"}
SAMPLING_ADAPT = {"mode", "max_depth", "max_evaluations", "min_span_deg"}
SAMPLING_ADAPT_MM = {"mode", "max_depth", "max_evaluations", "min_span_mm"}
SAMPLING_UNIF = {"mode", "intervals", "max_evaluations"}

_ALLOWED_YAML_TAGS = {
    "tag:yaml.org,2002:map",
    "tag:yaml.org,2002:seq",
    "tag:yaml.org,2002:str",
    "tag:yaml.org,2002:int",
    "tag:yaml.org,2002:float",
    "tag:yaml.org,2002:bool",
    "tag:yaml.org,2002:null",
}


class StrictLoader(yaml.SafeLoader):
    def __init__(self, stream: Any) -> None:
        super().__init__(stream)
        self._visited: set[int] = set()
        self._depth = 0

    def construct_object(self, node: Any, deep: bool = False) -> Any:
        if id(node) in self._visited:
            raise ConfigError(
                "YAML aliases and merge keys are not allowed",
                location="config",
                remediation="repeat values literally instead of using anchors or '<<'",
            )
        self._visited.add(id(node))
        if node.tag not in _ALLOWED_YAML_TAGS:
            raise ConfigError(
                f"unsafe or unsupported YAML tag: {node.tag}",
                location="config",
                remediation="use plain YAML scalars, sequences and mappings only",
            )
        return super().construct_object(node, deep=deep)

    def _bounded(self, node: Any, kind: str) -> Any:
        self._depth += 1
        if self._depth > MAX_CONFIG_DEPTH:
            raise ConfigError(
                f"configuration nesting exceeds depth {MAX_CONFIG_DEPTH}",
                location="config",
            )
        try:
            if kind == "map":
                for key_node, _ in node.value:
                    if not isinstance(key_node, yaml.ScalarNode) or key_node.tag != "tag:yaml.org,2002:str":
                        raise ConfigError("mapping keys must be strings", location="config")
                result = super().construct_mapping(node, deep=False)
                if len(result) != len(node.value):
                    raise ConfigError("duplicate mapping key in YAML", location="config")
                return result
            return super().construct_sequence(node, deep=False)
        finally:
            self._depth -= 1

    def construct_mapping(self, node: Any, deep: bool = False) -> Any:
        return self._bounded(node, "map")

    def construct_sequence(self, node: Any, deep: bool = False) -> Any:
        return self._bounded(node, "seq")


def _json_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if not isinstance(key, str):
            raise ConfigError("JSON object keys must be strings", location="config")
        if key in out:
            raise ConfigError(f"duplicate JSON key: {key}", location="config")
        out[key] = value
    return out


def _reject_constant(value: str) -> None:
    raise ConfigError(f"nonstandard JSON constant is not allowed: {value}", location="config")


def parse_document(text: str) -> dict[str, Any]:
    if len(text.encode("utf-8")) > MAX_CONFIG_BYTES:
        raise ConfigError(f"configuration exceeds {MAX_CONFIG_BYTES} bytes", location="config")
    stripped = text.lstrip()
    if not stripped:
        raise ConfigError("configuration is empty", location="config")
    if stripped.startswith("{"):
        try:
            obj = json.loads(text, object_pairs_hook=_json_pairs, parse_constant=_reject_constant)
        except ConfigError:
            raise
        except json.JSONDecodeError as exc:
            raise ConfigError(f"invalid JSON: {exc.msg}", location=f"line {exc.lineno}") from exc
        if not isinstance(obj, dict):
            raise ConfigError("configuration root must be an object", location="config")
        return obj
    try:
        docs = list(yaml.load_all(text, Loader=StrictLoader))
    except ConfigError:
        raise
    except yaml.YAMLError as exc:
        raise ConfigError(f"invalid YAML: {exc}", location="config") from exc
    if len(docs) != 1 or docs[0] is None:
        raise ConfigError("configuration must contain exactly one YAML document", location="config")
    if not isinstance(docs[0], dict):
        raise ConfigError("configuration root must be a mapping", location="config")
    return docs[0]


def _check_keys(obj: dict[str, Any], allowed: set[str], where: str) -> None:
    unknown = sorted(set(obj) - allowed)
    if unknown:
        raise ConfigError(f"unknown key(s) in {where}: {', '.join(unknown)}", location=where)


def _number(value: Any, where: str, *, integer: bool = False, positive: bool = False) -> float | int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(f"{where} must be a number (strings and booleans are not coerced)", location=where)
    if not math.isfinite(value):
        raise ConfigError(f"{where} must be finite (NaN/Infinity are not allowed)", location=where)
    if integer:
        if not isinstance(value, int):
            raise ConfigError(f"{where} must be an integer", location=where)
        if positive and value <= 0:
            raise ConfigError(f"{where} must be a positive integer", location=where)
        return value
    if positive and value <= 0:
        raise ConfigError(f"{where} must be positive", location=where)
    return float(value)


def _vector(value: Any, where: str) -> tuple[float, float, float]:
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise ConfigError(f"{where} must be a 3-element vector", location=where)
    return tuple(float(_number(v, f"{where}[{i}]")) for i, v in enumerate(value))  # type: ignore[return-value]


def _bounded_coordinate(value: float, where: str) -> None:
    if abs(value) > MAX_COORDINATE_MM:
        raise ConfigError(
            f"{where} exceeds the supported coordinate magnitude of {MAX_COORDINATE_MM:g}",
            location=where,
            remediation="use a world frame scaled to the supported millimetre range",
        )


def _resolve_part(raw: Any, source_dir: Path, where: str) -> tuple[Path, str, str]:
    if not isinstance(raw, str) or not raw:
        raise ConfigError(f"{where}.file must be a non-empty string", location=where)
    if "\x00" in raw:
        raise ConfigError(f"{where}.file contains a NUL byte", location=where)
    if "://" in raw or raw.startswith(("\\\\", "//")):
        raise ConfigError(
            f"{where}.file must be a local relative STEP file (URLs/UNC are rejected)", location=where
        )
    if re.match(r"^[A-Za-z]:", raw) or PureWindowsPath(raw).drive:
        raise ConfigError(f"{where}.file must not be absolute or drive-relative", location=where)
    path = Path(raw)
    if path.is_absolute() or ".." in path.parts:
        raise ConfigError(f"{where}.file must be relative and must not traverse parents", location=where)
    if path.suffix.lower() not in (".step", ".stp"):
        raise ConfigError(f"{where}.file must have a .step or .stp extension", location=where)
    if not path.name or path.name in (".", ".."):
        raise ConfigError(f"{where}.file is not a file name", location=where)
    resolved = (source_dir / path).resolve()
    root = source_dir.resolve()
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise ConfigError(f"{where}.file escapes the configuration directory", location=where) from exc
    if resolved.is_symlink():
        try:
            resolved.resolve().relative_to(root)
        except ValueError as exc:
            raise ConfigError(
                f"{where}.file is a link outside the configuration directory", location=where
            ) from exc
    if not resolved.is_file():
        raise ConfigError(f"{where}.file does not exist: {path.name}", location=where)
    size = resolved.stat().st_size
    if size == 0 or size > MAX_CAD_BYTES:
        raise ConfigError(f"{where}.file must be non-empty and <= {MAX_CAD_BYTES} bytes", location=where)
    digest = hashlib.sha256(resolved.read_bytes()).hexdigest()
    return resolved, path.name, digest


def validate_document(obj: dict[str, Any], source_dir: Path, config_file: Path) -> Config:
    _check_keys(obj, ROOT_KEYS, "root")
    version = _number(obj.get("schema_version"), "schema_version", integer=True)
    if version != 1:
        raise ConfigError(f"unsupported schema_version: {version}", location="schema_version")
    name = obj.get("name")
    if not isinstance(name, str) or not name or len(name) > 64 or any(ord(c) < 32 for c in name):
        raise ConfigError(
            "name must be a non-empty string of at most 64 printable characters", location="name"
        )
    units = obj.get("units")
    if units != "mm":
        raise ConfigError("only units 'mm' is supported in v1", location="units")

    parts: dict[str, PartRef] = {}
    seen_ids: dict[str, str] = {}
    for role in ("moving", "fixed"):
        raw = obj.get(role)
        if not isinstance(raw, dict):
            raise ConfigError(f"{role} must be a mapping", location=role)
        _check_keys(raw, PART_KEYS, role)
        ident = raw.get("id")
        if not isinstance(ident, str) or not ID_RE.match(ident):
            raise ConfigError(f"{role}.id must match [A-Za-z][A-Za-z0-9_-]{{0,63}}", location=f"{role}.id")
        folded = ident.lower()
        if folded in seen_ids:
            raise ConfigError(
                f"moving/fixed ids must be distinct ignoring case (collision: {seen_ids[folded]})",
                location=f"{role}.id",
            )
        seen_ids[folded] = role
        path, filename, digest = _resolve_part(raw.get("file"), source_dir, role)
        parts[role] = PartRef(path=path, id=ident, file=filename, digest=digest)

    raw_motion = obj.get("motion")
    if not isinstance(raw_motion, dict):
        raise ConfigError("motion must be a mapping", location="motion")
    kind = raw_motion.get("kind")
    if kind == "revolute":
        _check_keys(raw_motion, MOTION_REV, "motion")
        origin = _vector(raw_motion.get("origin_mm"), "motion.origin_mm")
        for i, c in enumerate(origin):
            _bounded_coordinate(c, f"motion.origin_mm[{i}]")
        axis = normalize_axis(_vector(raw_motion.get("axis"), "motion.axis"))
        start = float(_number(raw_motion.get("start_deg"), "motion.start_deg"))
        end = float(_number(raw_motion.get("end_deg"), "motion.end_deg"))
        unit = "deg"
    elif kind == "prismatic":
        _check_keys(raw_motion, MOTION_PRIS, "motion")
        origin = (0.0, 0.0, 0.0)
        axis = normalize_axis(_vector(raw_motion.get("axis"), "motion.axis"))
        start = float(_number(raw_motion.get("start_mm"), "motion.start_mm"))
        end = float(_number(raw_motion.get("end_mm"), "motion.end_mm"))
        unit = "mm"
    else:
        raise ConfigError("motion.kind must be 'revolute' or 'prismatic'", location="motion.kind")
    span = end - start
    if not (0.0 < span <= (360.0 if unit == "deg" else MAX_TRAVEL)):
        raise ConfigError(
            f"motion span must satisfy 0 < end - start <= {360.0 if unit == 'deg' else MAX_TRAVEL:g} {unit}",
            location="motion",
        )
    if abs(start) > MAX_TRAVEL or abs(end) > MAX_TRAVEL:
        raise ConfigError(f"coordinate magnitude exceeds supported bound {MAX_TRAVEL:g}", location="motion")
    motion = MotionConfig(kind, origin, axis, start, end, unit)

    raw_sampling = obj.get("sampling")
    if not isinstance(raw_sampling, dict):
        raise ConfigError("sampling must be a mapping", location="sampling")
    mode = raw_sampling.get("mode")
    budget = int(_number(raw_sampling.get("max_evaluations"), "sampling.max_evaluations", integer=True))
    if not (3 <= budget <= 100000):
        raise ConfigError(
            "sampling.max_evaluations must be between 3 and 100000 inclusive",
            location="sampling.max_evaluations",
        )
    if mode == "adaptive":
        allowed = SAMPLING_ADAPT if unit == "deg" else SAMPLING_ADAPT_MM
        _check_keys(raw_sampling, allowed, "sampling")
        depth = int(_number(raw_sampling.get("max_depth"), "sampling.max_depth", integer=True))
        if not (0 <= depth <= 24):
            raise ConfigError(
                "sampling.max_depth must be an integer from 0 to 24", location="sampling.max_depth"
            )
        key = "min_span_deg" if unit == "deg" else "min_span_mm"
        min_span = float(_number(raw_sampling.get(key), f"sampling.{key}", positive=True))
        sampling = SamplingConfig(mode, depth, budget, min_span, key.split("_")[-1], None)
    elif mode == "uniform":
        _check_keys(raw_sampling, SAMPLING_UNIF, "sampling")
        intervals = int(
            _number(raw_sampling.get("intervals"), "sampling.intervals", integer=True, positive=True)
        )
        if budget < intervals + 1:
            raise ConfigError(
                "sampling.max_evaluations must be at least intervals + 1 for a uniform sweep",
                location="sampling",
            )
        sampling = SamplingConfig(mode, 0, budget, 0.0, unit, int(intervals))
    else:
        raise ConfigError("sampling.mode must be 'adaptive' or 'uniform'", location="sampling.mode")

    checks = parse_checks(obj.get("checks"), allow_clearance_alias=True)
    return Config(
        source_dir=source_dir,
        config_file=config_file,
        name=name,
        units=units,
        moving=parts["moving"],
        fixed=parts["fixed"],
        motion=motion,
        sampling=sampling,
        checks=checks,
    )


def load_config(path: str | os.PathLike[str]) -> Config:
    """Parse, validate and confine a YAML or JSON configuration file."""
    p = Path(path)
    if not p.is_file():
        raise ConfigError(f"configuration file does not exist: {p.name}", location=str(p))
    raw = p.read_bytes()
    if len(raw) > MAX_CONFIG_BYTES:
        raise ConfigError(f"configuration exceeds {MAX_CONFIG_BYTES} bytes", location=str(p))
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ConfigError("configuration must be UTF-8", location=str(p)) from exc
    document = parse_document(text)
    return validate_document(document, p.resolve().parent, p.resolve())


def parse_checks(raw_checks: Any, *, allow_clearance_alias: bool = False) -> ChecksConfig:
    if not isinstance(raw_checks, dict):
        raise ConfigError("checks must be a mapping", location="checks")
    _check_keys(raw_checks, ASSEMBLY_CHECK_KEYS if allow_clearance_alias else CHECK_KEYS, "checks")
    has_required = "required_gap_mm" in raw_checks
    has_minimum = "min_clearance_mm" in raw_checks
    if allow_clearance_alias:
        if has_required == has_minimum:
            raise ConfigError(
                "checks must specify exactly one of required_gap_mm or min_clearance_mm",
                location="checks",
                remediation="use min_clearance_mm (including 0 for exact contact) or legacy required_gap_mm",
            )
        gap_key = "min_clearance_mm" if has_minimum else "required_gap_mm"
        raw_gap = raw_checks.get(gap_key)
        if has_minimum:
            g = float(_number(raw_gap, "checks.min_clearance_mm"))
            if g < 0:
                raise ConfigError(
                    "checks.min_clearance_mm must be nonnegative", location="checks.min_clearance_mm"
                )
        else:
            g = float(_number(raw_gap, "checks.required_gap_mm", positive=True))
    else:
        gap_key = "required_gap_mm"
        g = float(_number(raw_checks.get("required_gap_mm"), "checks.required_gap_mm", positive=True))
    e = float(
        _number(raw_checks.get("numerical_allowance_mm"), "checks.numerical_allowance_mm", positive=True)
    )
    band = float(_number(raw_checks.get("contact_band_mm"), "checks.contact_band_mm", positive=True))
    vtol = float(
        _number(raw_checks.get("volume_tolerance_mm3"), "checks.volume_tolerance_mm3", positive=True)
    )
    if g <= 0 and not (allow_clearance_alias and gap_key == "min_clearance_mm"):
        raise ConfigError(
            "required_gap_mm must be strictly positive; use min_clearance_mm "
            "(including 0 for exact contact) when zero clearance is intended",
            location="checks.required_gap_mm",
        )
    if band > e:
        raise ConfigError("require contact_band_mm <= numerical_allowance_mm", location="checks")
    if g > 0 and not (band <= e < g):
        raise ConfigError(
            "require contact_band_mm <= numerical_allowance_mm < required_gap_mm",
            location="checks",
        )
    return ChecksConfig(g, e, band, vtol, gap_key)
