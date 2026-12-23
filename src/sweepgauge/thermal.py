"""Thermo-mechanical multi-temperature assembly screening.

Every temperature case rescales each part uniformly about its zero-pose
``thermal_anchor_mm`` with the linear free-expansion factor
``s = 1 + alpha * (T - T_ref)`` and re-runs the complete all-pairs adaptive
screen. Thermal CTE/temperature uncertainty is folded into the additive
worst-case tolerance budget (and the advisory RSS) alongside manufacturing
tolerances. No OpenCASCADE object crosses this module boundary except through
the lazy geometry adapter.
"""

from __future__ import annotations

import csv
import json
import math
import tempfile
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, replace
from itertools import combinations
from pathlib import Path
from typing import Any

from ._version import __version__
from .assembly import _assess, _placed, _prepare, _verify
from .errors import ConfigError, OutputError
from .geometry.occt import backend_version, parallel_cylinder_radial_gap, scale_about_anchor
from .materials import (
    MaterialSpec,
    ThermalEnvironment,
    characteristic_length_mm,
    check_temperature_windows,
    is_temperature_in_window,
    scale_aabb_about_anchor,
    temperature_tag,
    thermal_scale,
    thermal_uncertainty_mm,
)
from .mechanism import Assembly, Link
from .model import GEOMETRY_OVERLAP, sanitize

THERMAL_SCHEMA_VERSION = 1
CSV_COLUMNS = (
    "temperature_c",
    "status",
    "min_gap_mm",
    "max_overlap_mm3",
    "thermal_allowance_mm",
    "worst_case_margin_mm",
    "critical_pair",
    "total_evaluations",
)
PAIR_SEVERITY = {
    "FAIL": 0,
    "BUDGET_SHORTFALL": 1,
    "UNRESOLVED": 2,
    "SAMPLED_ONLY": 2,
    "SCREENED_UNDER_ASSUMPTIONS": 3,
}

ASSUMPTIONS: tuple[str, ...] = (
    "Isothermal free expansion: each part is uniformly scaled by "
    "s_i = 1 + alpha_i * (T - T_ref) about its thermal_anchor_mm in the shared "
    "zero-pose frame; no thermal gradients, creep, phase change, contact "
    "conductance or mounting preload are modelled.",
    "Joint coordinates are evaluated at their authored waypoint values. "
    "Thermal scaling rescales part geometry and, when couple_joint_mounts is "
    "true, moves revolute joint mount origins with the parent part expansion; "
    "it does not rescale joint travel or indexing values.",
    "Thermal uncertainty a_th,i = L_char,i * (|delta_T| * delta_alpha_i + "
    "|alpha_i| * delta_T_uncertainty) is added to manufacturing tolerance terms "
    "in the additive worst-case budget; advisory RSS is informational only. "
    "The uncertainty model is first order. A coupled pivot shift adds up to twice "
    "the parent origin uncertainty below the common ancestor.",
    "Linear effective CTE values are nominal catalogue or user-supplied inputs; "
    "engineering sign-off still requires verifying the actual material grade, "
    "temper conditions and temperature history.",
)


@dataclass(frozen=True)
class ThermalAssemblyReport(Mapping[str, Any]):
    """Returned thermal report with mapping and attribute access."""

    document: dict[str, Any]
    temperatures: tuple[dict[str, Any], ...] = ()
    out_dir: Path | None = None

    @property
    def status(self) -> str:
        return str(self.document.get("status"))

    @property
    def exit_code(self) -> int:
        return int(self.document.get("exit_code", 2))

    def to_dict(self) -> dict[str, Any]:
        return self.document

    def __getitem__(self, key: str) -> Any:
        return self.document[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self.document)

    def __len__(self) -> int:
        return len(self.document)


def _dump_json(path: Path, document: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(sanitize(document), indent=2, ensure_ascii=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )


def _material_map(model: Assembly) -> dict[str, MaterialSpec]:
    materials: dict[str, MaterialSpec] = {}
    missing: list[str] = []
    for link in model.links:
        if link.material is None:
            missing.append(link.part.id)
        else:
            materials[link.part.id] = link.material
    if missing:
        raise ConfigError(
            "thermal analysis requires a material for every part; missing: " + ", ".join(sorted(missing)),
            location="parts",
        )
    return materials


def _extrapolation_assumption(warning: str) -> str:
    return f"CTE extrapolation disclosure: {warning}"


def _temperature_links(model: Assembly, scales: dict[str, float]) -> tuple[Link, ...]:
    if model.thermal is None or not model.thermal.couple_joint_mounts:
        return model.links
    origins = model.thermal_joint_origins(scales)
    links: list[Link] = []
    for link in model.links:
        if link.motion is not None and link.part.id in origins:
            link = replace(link, motion=replace(link.motion, origin_mm=origins[link.part.id]))
        links.append(link)
    return tuple(links)


def _pair_metrics(result: dict[str, Any]) -> dict[str, Any]:
    critical = result["critical"]
    nominal_gap = critical.get("gap_mm")
    geometry = critical.get("geometry")
    volume = critical.get("volume_mm3")
    overlap_volume = (
        float(volume)
        if geometry == GEOMETRY_OVERLAP and isinstance(volume, (int, float)) and volume > 0.0
        else 0.0
    )
    pair_thermal = math.fsum(t["mm"] for t in result["terms"] if t["source"].startswith("thermal"))
    budget = float(result["budget_mm"])
    sampled = None if nominal_gap is None else float(nominal_gap) - result["target_mm"]
    # Only a screened interval carries a path-wide lower bound. Preserve a
    # witnessed shortfall even when other portions of the path are unresolved.
    margin = result["margin_mm"]
    if sampled is not None and sampled <= 0:
        margin = sampled
    return {
        "nominal_gap_mm": nominal_gap,
        "nominal_volume_mm3": volume,
        "overlap_volume_mm3": overlap_volume,
        "thermal_allowance_mm": pair_thermal,
        "sampled_margin_mm": sampled,
        "worst_case_margin_mm": margin,
        "manufacturing_budget_mm": budget - pair_thermal,
    }


def _case_document(
    model: Assembly,
    environment: ThermalEnvironment,
    temperature_c: float,
    scales: dict[str, float],
    material_details: dict[str, dict[str, Any]],
    thermal_uncertainties: dict[str, float],
    warnings: list[str],
    pairs: list[dict[str, Any]],
) -> dict[str, Any]:
    checks = model.checks
    pairs = [dict(pair) for pair in pairs]
    for pair in pairs:
        pair.update(_pair_metrics(pair))
    counts = {
        name: sum(pair["status"] == name for pair in pairs)
        for name in ("FAIL", "BUDGET_SHORTFALL", "UNRESOLVED", "SCREENED_UNDER_ASSUMPTIONS")
    }
    known_gaps = [pair["nominal_gap_mm"] for pair in pairs if pair["nominal_gap_mm"] is not None]
    min_gap = min(known_gaps) if len(known_gaps) == len(pairs) and known_gaps else None
    max_overlap = max((pair["overlap_volume_mm3"] for pair in pairs), default=0.0)
    thermal_allowance = max((pair["thermal_allowance_mm"] for pair in pairs), default=0.0)
    margins = [pair["worst_case_margin_mm"] for pair in pairs]
    worst_case_margin = _minimum_margin(margins)
    zero_gap = any(
        pair["nominal_gap_mm"] is not None and float(pair["nominal_gap_mm"]) <= 0.0 for pair in pairs
    )
    overlap_detected = any(pair["overlap_volume_mm3"] > 0.0 for pair in pairs) or any(
        pair["critical"].get("geometry") == GEOMETRY_OVERLAP for pair in pairs
    )
    reserve_shortfall = any(
        pair["status"] == "BUDGET_SHORTFALL"
        or (pair["worst_case_margin_mm"] is not None and float(pair["worst_case_margin_mm"]) < 0.0)
        for pair in pairs
    )
    any_unresolved = any(pair["status"] in ("UNRESOLVED", "SAMPLED_ONLY") for pair in pairs)

    def pair_order(pair: dict[str, Any]) -> tuple[Any, ...]:
        gap = pair["nominal_gap_mm"]
        margin = pair["worst_case_margin_mm"]
        return (
            PAIR_SEVERITY.get(pair["status"], 4),
            margin if margin is not None else -math.inf,
            gap if gap is not None else -math.inf,
            pair["a"],
            pair["b"],
        )

    critical_pair = min(pairs, key=pair_order)
    critical = {
        "pair": [critical_pair["a"], critical_pair["b"]],
        "t": critical_pair["critical"]["t"],
        "gap_mm": critical_pair["nominal_gap_mm"],
        "volume_mm3": critical_pair["nominal_volume_mm3"],
        "geometry": critical_pair["critical"].get("geometry"),
        "status": critical_pair["status"],
        "worst_case_margin_mm": critical_pair["worst_case_margin_mm"],
    }

    if overlap_detected or zero_gap or reserve_shortfall or counts["FAIL"] or counts["BUDGET_SHORTFALL"]:
        exit_code, status = 1, "FAIL"
    elif counts["UNRESOLVED"] or any_unresolved or min_gap is None or worst_case_margin is None:
        exit_code, status = 3, "UNRESOLVED"
    else:
        exit_code, status = 0, "SCREENED_UNDER_ASSUMPTIONS"

    assumptions = list(ASSUMPTIONS)
    assumptions.extend(_extrapolation_assumption(warning) for warning in warnings)
    delta_temp = float(temperature_c) - environment.reference_temp_c
    return {
        "schema_version": THERMAL_SCHEMA_VERSION,
        "command": "thermal",
        "name": model.name,
        "temperature_c": float(temperature_c),
        "reference_temp_c": environment.reference_temp_c,
        "delta_temp_c": delta_temp,
        "status": status,
        "exit_code": exit_code,
        "tool": {"name": "sweepgauge", "version": __version__},
        "kernel": backend_version(),
        "checks": checks.normalized(),
        "sampling": {"max_depth": model.max_depth, "max_poses_per_pair": model.max_poses},
        "thermal": environment.to_dict(),
        "materials": material_details,
        "scale_factors": {key: scales[key] for key in scales},
        "thermal_uncertainty_mm": {key: thermal_uncertainties[key] for key in thermal_uncertainties},
        "min_gap_mm": min_gap,
        "max_overlap_mm3": max_overlap,
        "thermal_allowance_mm": thermal_allowance,
        "worst_case_margin_mm": worst_case_margin,
        "critical": critical,
        "flags": {
            "overlap": overlap_detected,
            "zero_gap": zero_gap,
            "reserve_shortfall": reserve_shortfall,
            "unresolved": bool(counts["UNRESOLVED"] or any_unresolved),
        },
        "critical_pair": "/".join(critical["pair"]),
        "critical_pose_t": critical["t"],
        "counts": counts,
        "pair_count": len(pairs),
        "total_evaluations": sum(int(pair["evaluations"]) for pair in pairs),
        "pairs": pairs,
        "thermal_warnings": list(warnings),
        "assumptions": assumptions,
    }


def _minimum_margin(margins: list[float | None]) -> float | None:
    known = [v for v in margins if v is not None]
    if known and (len(known) == len(margins) or min(known) < 0):
        return min(known)
    return None


def _run_thermal_model(
    model: Assembly,
    *,
    out_dir: Path | None,
    tight_bounds: bool,
    temperatures_c: tuple[float, ...] | None,
) -> ThermalAssemblyReport:
    environment = model.thermal
    if environment is None:
        if temperatures_c is None:
            raise ConfigError(
                "thermal analysis requires a root 'thermal' mapping in the manifest",
                location="thermal",
            )
        environment = ThermalEnvironment(temperatures_c=temperatures_c)
    elif temperatures_c is not None:
        environment = replace(environment, temperatures_c=tuple(temperatures_c))
    model = replace(model, thermal=environment)
    materials = _material_map(model)

    # Domain and scale guards run before any OpenCASCADE or STEP work so an
    # out-of-window material fails fast with exit 2.
    warnings_by_temperature: dict[float, list[str]] = {}
    scales_by_temperature: dict[float, dict[str, float]] = {}
    for temperature_c in environment.temperatures_c:
        warnings_by_temperature[temperature_c] = check_temperature_windows(
            materials,
            tuple(dict.fromkeys((environment.reference_temp_c, temperature_c))),
            allow_extrapolated_cte=environment.allow_extrapolated_cte,
        )
        scales: dict[str, float] = {}
        for link in model.links:
            assert link.material is not None
            scales[link.part.id] = thermal_scale(link.material, temperature_c, environment.reference_temp_c)
        scales_by_temperature[temperature_c] = scales

    if out_dir is not None:
        out_dir = Path(out_dir).absolute()
        if out_dir.exists() or out_dir.is_symlink():
            raise OutputError("Use a new thermal output directory")

    _verify(model)
    api, base, metadata, _ = _prepare(model)

    characteristic: dict[str, float] = {}
    base_materials: dict[str, dict[str, Any]] = {}
    for link in model.links:
        key = link.part.id
        assert link.material is not None
        spec = link.material
        anchor = link.thermal_anchor_mm
        length = characteristic_length_mm(metadata[key].aabb_mm, anchor)
        characteristic[key] = length
        base_materials[key] = {
            **spec.to_dict(),
            "sha256": link.part.digest,
            "thermal_anchor_mm": list(anchor),
            "characteristic_length_mm": length,
        }

    cases: list[dict[str, Any]] = []
    for temperature_c in environment.temperatures_c:
        scales = scales_by_temperature[temperature_c]
        thermal_model = replace(model, links=_temperature_links(model, scales))
        solids: dict[str, Any] = {}
        meta: dict[str, Any] = {}
        for link in model.links:
            key = link.part.id
            shape, original_meta = base[key], metadata[key]
            factor = scales[key]
            anchor = link.thermal_anchor_mm
            if factor == 1.0:
                solids[key] = shape
                meta[key] = original_meta
            else:
                solids[key] = scale_about_anchor(api, shape, anchor, factor)
                precision_scale = max(1.0, factor)
                meta[key] = replace(
                    original_meta,
                    max_topology_tolerance_mm=(original_meta.max_topology_tolerance_mm or 0)
                    * precision_scale,
                    step_uncertainty_mm=(original_meta.step_uncertainty_mm or 0) * precision_scale,
                    volume_mm3=original_meta.volume_mm3 * factor**3,
                    aabb_mm=scale_aabb_about_anchor(original_meta.aabb_mm, anchor, factor),
                )
        material_details: dict[str, dict[str, Any]] = {}
        thermal_uncertainties: dict[str, float] = {}
        for link in model.links:
            key = link.part.id
            assert link.material is not None
            spec = link.material
            uncertainty = thermal_uncertainty_mm(
                spec,
                temperature_c,
                environment.reference_temp_c,
                environment.temperature_uncertainty_c,
                characteristic[key],
            )
            thermal_uncertainties[key] = uncertainty
            material_details[key] = {
                **base_materials[key],
                "scale_factor": scales[key],
                "thermal_strain": scales[key] - 1.0,
                "thermal_uncertainty_mm": uncertainty,
                "extrapolated": not all(
                    is_temperature_in_window(spec, t) for t in (temperature_c, environment.reference_temp_c)
                ),
            }
        mount_allowances = {}
        if environment.couple_joint_mounts:
            for link in model.links:
                if link.parent and link.motion and link.motion.kind == "revolute":
                    arm = math.dist(link.motion.origin_mm, base_materials[link.parent]["thermal_anchor_mm"])
                    mount_allowances[link.part.id] = 2 * thermal_uncertainty_mm(
                        materials[link.parent],
                        temperature_c,
                        environment.reference_temp_c,
                        environment.temperature_uncertainty_c,
                        arm,
                    )
        thermal_terms = {
            key: {"part": key, "source": "thermal", "mm": value}
            for key, value in thermal_uncertainties.items()
            if value > 0.0
        }
        profile_cache: dict[str, dict[str, Any]] = {}
        pairs = [
            _assess(
                thermal_model,
                api,
                solids,
                meta,
                a,
                b,
                tight_bounds=tight_bounds,
                profile_cache=profile_cache,
                thermal_terms=thermal_terms,
                mount_allowances=mount_allowances,
            )
            for a, b in combinations((link.part.id for link in model.links), 2)
        ]
        case = _case_document(
            thermal_model,
            environment,
            temperature_c,
            scales,
            material_details,
            thermal_uncertainties,
            warnings_by_temperature[temperature_c],
            pairs,
        )
        critical = case["critical"]
        if critical["geometry"] == GEOMETRY_OVERLAP:
            a, b = critical["pair"]
            poses = thermal_model.transforms(critical["t"])
            radial = parallel_cylinder_radial_gap(
                api, _placed(api, solids[a], poses[a]), _placed(api, solids[b], poses[b])
            )
            if radial is not None:
                critical["signed_radial_gap_mm"] = radial
        cases.append(case)
    _verify(model)

    all_warnings: list[str] = []
    for case in cases:
        for warning in case["thermal_warnings"]:
            if warning not in all_warnings:
                all_warnings.append(warning)
    overall_assumptions = list(ASSUMPTIONS)
    overall_assumptions.extend(_extrapolation_assumption(warning) for warning in all_warnings)
    worst_case_margin = _minimum_margin([case["worst_case_margin_mm"] for case in cases])
    min_gap = (
        None
        if any(case["min_gap_mm"] is None for case in cases)
        else min(float(case["min_gap_mm"]) for case in cases)
    )
    thermal_allowance = max(float(case["thermal_allowance_mm"]) for case in cases)
    worst_critical = min(
        cases,
        key=lambda case: (
            0 if case["exit_code"] == 1 else 1 if case["exit_code"] == 3 else 2,
            case["worst_case_margin_mm"] if case["worst_case_margin_mm"] is not None else -math.inf,
            case["min_gap_mm"] if case["min_gap_mm"] is not None else -math.inf,
            case["temperature_c"],
        ),
    )
    if any(case["exit_code"] == 1 for case in cases):
        overall_exit, overall_status = 1, "FAIL"
    elif any(case["exit_code"] == 3 for case in cases):
        overall_exit, overall_status = 3, "UNRESOLVED"
    else:
        overall_exit, overall_status = 0, "SCREENED_UNDER_ASSUMPTIONS"

    summaries = [
        {
            "temperature_c": case["temperature_c"],
            "status": case["status"],
            "exit_code": case["exit_code"],
            "min_gap_mm": case["min_gap_mm"],
            "max_overlap_mm3": case["max_overlap_mm3"],
            "thermal_allowance_mm": case["thermal_allowance_mm"],
            "worst_case_margin_mm": case["worst_case_margin_mm"],
            "critical_pair": case["critical_pair"],
            "critical_pose_t": case["critical_pose_t"],
            "critical": case["critical"],
            "total_evaluations": case["total_evaluations"],
            "counts": case["counts"],
            "thermal_warnings": case["thermal_warnings"],
            "result_path": f"per_temp/T_{temperature_tag(case['temperature_c'])}/result.json",
        }
        for case in cases
    ]
    document: dict[str, Any] = {
        "schema_version": THERMAL_SCHEMA_VERSION,
        "command": "thermal",
        "name": model.name,
        "status": overall_status,
        "exit_code": overall_exit,
        "tool": {"name": "sweepgauge", "version": __version__},
        "tight_bounds": tight_bounds,
        "kernel": backend_version(),
        "reference_temp_c": environment.reference_temp_c,
        "temperature_uncertainty_c": environment.temperature_uncertainty_c,
        "couple_joint_mounts": environment.couple_joint_mounts,
        "allow_extrapolated_cte": environment.allow_extrapolated_cte,
        "temperatures_c": list(environment.temperatures_c),
        "thermal": environment.to_dict(),
        "materials": base_materials,
        "isothermal_free_expansion": True,
        "min_gap_mm": min_gap,
        "thermal_allowance_mm": thermal_allowance,
        "worst_case_margin_mm": worst_case_margin,
        "critical": worst_critical["critical"],
        "critical_temperature_c": worst_critical["temperature_c"],
        "total_evaluations": sum(case["total_evaluations"] for case in cases),
        "temperatures": summaries,
        "thermal_warnings": all_warnings,
        "assumptions": overall_assumptions,
    }
    if out_dir is not None:
        _write_outputs(out_dir, document, cases)
    return ThermalAssemblyReport(document=document, temperatures=tuple(cases), out_dir=out_dir)


def _format_number(value: Any) -> str:
    if value is None:
        return ""
    return repr(float(value))


def _write_outputs(
    out: Path,
    document: dict[str, Any],
    cases: list[dict[str, Any]],
) -> None:
    from .reporting.thermal_html import render

    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as temp:
        folder = Path(temp) / "thermal"
        folder.mkdir()
        _dump_json(folder / "thermal.json", document)
        with (folder / "thermal.csv").open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(CSV_COLUMNS)
            for case in cases:
                writer.writerow(
                    [
                        _format_number(case["temperature_c"]),
                        case["status"],
                        _format_number(case["min_gap_mm"]),
                        _format_number(case["max_overlap_mm3"]),
                        _format_number(case["thermal_allowance_mm"]),
                        _format_number(case["worst_case_margin_mm"]),
                        case["critical_pair"],
                        case["total_evaluations"],
                    ]
                )
        for case in cases:
            tag = temperature_tag(case["temperature_c"])
            _dump_json(folder / "per_temp" / f"T_{tag}" / "result.json", case)
        (folder / "thermal.md").write_text(_render_markdown(document, cases), encoding="utf-8")
        (folder / "thermal.html").write_text(render(document, cases), encoding="utf-8", newline="\n")
        if out.exists() or out.is_symlink():
            raise OutputError("Thermal destination appeared during analysis")
        folder.rename(out)


def _render_markdown(document: dict[str, Any], cases: list[dict[str, Any]]) -> str:
    lines = [
        f"# Thermal assembly study: {document['name']}",
        "",
        f"- Status: **{document['status']}** (exit {document['exit_code']})",
        f"- Reference temperature: {document['reference_temp_c']:g} degC",
        f"- Temperature uncertainty: {document['temperature_uncertainty_c']:g} degC",
        f"- Isothermal free expansion: {document['isothermal_free_expansion']}",
        f"- Coupled joint mounts: {document['couple_joint_mounts']}",
        "",
        "| T (degC) | Status | Min nominal gap (mm) | Max overlap (mm^3) | "
        "Thermal allowance (mm) | Worst-case margin (mm) | Critical pair | Evaluations |",
        "|---:|---|---:|---:|---:|---:|---|---:|",
    ]
    for case in cases:
        lines.append(
            "| {:.6g} | {} | {} | {} | {} | {} | {} | {} |".format(
                case["temperature_c"],
                case["status"],
                _fmt_md(case["min_gap_mm"]),
                _fmt_md(case["max_overlap_mm3"]),
                _fmt_md(case["thermal_allowance_mm"]),
                _fmt_md(case["worst_case_margin_mm"]),
                case["critical_pair"],
                case["total_evaluations"],
            )
        )
    if document["thermal_warnings"]:
        lines.extend(["", "## Thermal warnings", ""])
        lines.extend(f"- {warning}" for warning in document["thermal_warnings"])
    lines.extend(["", "## Assumptions", ""])
    lines.extend(f"- {item}" for item in document["assumptions"])
    lines.append("")
    return "\n".join(lines)


def _fmt_md(value: Any) -> str:
    return "n/a" if value is None else f"{float(value):.9g}"


def analyze_thermal_assembly(
    manifest_path: str | Path,
    *,
    out_dir: str | Path | None = None,
    tight_bounds: bool = False,
) -> ThermalAssemblyReport:
    """Screen a thermal assembly manifest at every configured temperature."""
    from .mechanism import load_assembly

    model = load_assembly(manifest_path)
    if model.thermal is None:
        raise ConfigError(
            "thermal analysis requires a root 'thermal' mapping in the manifest",
            location="thermal",
        )
    return _run_thermal_model(
        model,
        out_dir=Path(out_dir) if out_dir is not None else None,
        tight_bounds=bool(tight_bounds),
        temperatures_c=None,
    )


def analyze_thermal_manifest(
    manifest_path: str | Path,
    *,
    out_dir: str | Path | None = None,
    tight_bounds: bool = False,
    temperatures_c: tuple[float, ...] | None = None,
) -> ThermalAssemblyReport:
    """Internal CLI entry point supporting a temperature-list override."""
    from .mechanism import load_assembly

    model = load_assembly(manifest_path)
    return _run_thermal_model(
        model,
        out_dir=Path(out_dir) if out_dir is not None else None,
        tight_bounds=bool(tight_bounds),
        temperatures_c=temperatures_c,
    )


def _parse_temperature_override(raw: str) -> tuple[float, ...]:
    parts = [piece.strip() for piece in raw.split(",")]
    if not parts or any(not piece for piece in parts):
        raise ConfigError(
            "temperatures must be a comma-separated list of numbers",
            location="--temperatures-c",
        )
    try:
        values = tuple(float(piece) for piece in parts)
    except ValueError as exc:
        raise ConfigError(
            "temperatures must be a comma-separated list of numbers",
            location="--temperatures-c",
        ) from exc
    # Validate through the frozen environment parser so duplicates and guard
    # violations share the same exit-2 diagnostics as manifest values.
    ThermalEnvironment(temperatures_c=values)
    return values
