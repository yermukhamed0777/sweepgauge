"""Pure-Python thermo-mechanical material properties and expansion helpers.

This module deliberately has no OpenCASCADE dependency. It defines the built-in
material catalogue, strict manifest parsing helpers and the conservative
free-expansion arithmetic used by the thermal assembly study.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .errors import ConfigError

CTE_MIN_PER_K = -50e-6
CTE_MAX_PER_K = 500e-6
SCALE_MIN = 0.5
SCALE_MAX = 1.5
ABSOLUTE_ZERO_C = -273.15
DEFAULT_REFERENCE_TEMP_C = 20.0
DEFAULT_THERMAL_ANCHOR_MM = (0.0, 0.0, 0.0)
MAX_TEMPERATURES = 64
CUSTOM_MATERIAL_KEYS = frozenset({"cte_per_k", "cte_uncertainty_per_k", "valid_temp_c"})


def _finite_number(value: Any, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(f"{where} must be a number (strings and booleans are not coerced)", location=where)
    result = float(value)
    if not math.isfinite(result):
        raise ConfigError(f"{where} must be finite (NaN/Infinity are not allowed)", location=where)
    return result


def _temperature(value: Any, where: str) -> float:
    result = _finite_number(value, where)
    if result <= ABSOLUTE_ZERO_C:
        raise ConfigError(f"{where} must be above absolute zero ({ABSOLUTE_ZERO_C:g} degC)", location=where)
    return result


@dataclass(frozen=True)
class MaterialSpec:
    """Frozen linear thermal-expansion material description."""

    key: str
    name: str
    category: str
    cte_per_k: float
    cte_uncertainty_per_k: float
    valid_temp_c: tuple[float, float] | None = None
    notes: str = ""
    cte_status: str = "unsourced"
    cte_source: str = ""
    cte_source_temp: str = ""
    uncertainty_status: str = "unsourced"
    window_status: str = "unsourced"

    def __post_init__(self) -> None:
        if not isinstance(self.key, str) or not self.key:
            raise ConfigError("material key must be a non-empty string", location="material.key")
        if not isinstance(self.name, str) or not self.name:
            raise ConfigError("material name must be a non-empty string", location="material.name")
        if not isinstance(self.category, str) or not self.category:
            raise ConfigError("material category must be a non-empty string", location="material.category")
        cte = _finite_number(self.cte_per_k, "material.cte_per_k")
        uncertainty = _finite_number(self.cte_uncertainty_per_k, "material.cte_uncertainty_per_k")
        if not (CTE_MIN_PER_K <= cte <= CTE_MAX_PER_K):
            raise ConfigError(
                f"material CTE {cte:g} 1/K is outside the supported physical guard "
                f"[{CTE_MIN_PER_K:g}, {CTE_MAX_PER_K:g}] 1/K",
                location="material.cte_per_k",
                remediation="supply an effective linear CTE within the documented range",
            )
        if uncertainty < 0.0:
            raise ConfigError(
                "material CTE uncertainty must be nonnegative", location="material.cte_uncertainty_per_k"
            )
        window: tuple[float, float] | None = None
        if self.valid_temp_c is not None:
            raw = self.valid_temp_c
            if not isinstance(raw, (tuple, list)) or len(raw) != 2:
                raise ConfigError(
                    "material valid_temp_c must contain [min_c, max_c]", location="material.valid_temp_c"
                )
            lo = _temperature(raw[0], "material.valid_temp_c[0]")
            hi = _temperature(raw[1], "material.valid_temp_c[1]")
            if not lo < hi:
                raise ConfigError(
                    "material valid_temp_c lower bound must be below upper bound",
                    location="material.valid_temp_c",
                )
            window = (lo, hi)
        if not isinstance(self.notes, str):
            raise ConfigError("material notes must be a string", location="material.notes")
        for field_name in ("cte_status", "uncertainty_status", "window_status"):
            value = getattr(self, field_name)
            if value not in {"sourced", "unsourced"}:
                raise ConfigError(
                    f"material {field_name} must be 'sourced' or 'unsourced'",
                    location=f"material.{field_name}",
                )
        for field_name in ("cte_source", "cte_source_temp"):
            if not isinstance(getattr(self, field_name), str):
                raise ConfigError(
                    f"material {field_name} must be a string", location=f"material.{field_name}"
                )
        if self.cte_status == "sourced" and not (self.cte_source and self.cte_source_temp):
            raise ConfigError(
                "a sourced CTE must name the handbook or datasheet and the source temperature range",
                location="material.cte_source",
            )
        object.__setattr__(self, "cte_per_k", cte)
        object.__setattr__(self, "cte_uncertainty_per_k", uncertainty)
        object.__setattr__(self, "valid_temp_c", window)

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "name": self.name,
            "category": self.category,
            "cte_per_k": self.cte_per_k,
            "cte_uncertainty_per_k": self.cte_uncertainty_per_k,
            "valid_temp_c": list(self.valid_temp_c) if self.valid_temp_c else None,
            "notes": self.notes,
            "cte_status": self.cte_status,
            "cte_source": self.cte_source,
            "cte_source_temp": self.cte_source_temp,
            "uncertainty_status": self.uncertainty_status,
            "window_status": self.window_status,
        }


@dataclass(frozen=True)
class ThermalEnvironment:
    """Reference state and temperature cases for a thermal assembly run."""

    reference_temp_c: float = DEFAULT_REFERENCE_TEMP_C
    temperatures_c: tuple[float, ...] = ()
    temperature_uncertainty_c: float = 0.0
    couple_joint_mounts: bool = False
    allow_extrapolated_cte: bool = False

    def __post_init__(self) -> None:
        reference = _temperature(self.reference_temp_c, "thermal.reference_temp_c")
        uncertainty = _finite_number(self.temperature_uncertainty_c, "thermal.temperature_uncertainty_c")
        if uncertainty < 0.0:
            raise ConfigError(
                "thermal.temperature_uncertainty_c must be nonnegative",
                location="thermal.temperature_uncertainty_c",
            )
        if not isinstance(self.temperatures_c, (tuple, list)) or not self.temperatures_c:
            raise ConfigError(
                "thermal.temperatures_c must contain at least one temperature",
                location="thermal.temperatures_c",
            )
        if len(self.temperatures_c) > MAX_TEMPERATURES:
            raise ConfigError(
                f"thermal.temperatures_c supports at most {MAX_TEMPERATURES} entries",
                location="thermal.temperatures_c",
            )
        temps = tuple(
            _temperature(v, f"thermal.temperatures_c[{i}]") for i, v in enumerate(self.temperatures_c)
        )
        if len(set(temps)) != len(temps):
            raise ConfigError(
                "thermal.temperatures_c must not contain duplicate temperatures",
                location="thermal.temperatures_c",
            )
        if type(self.couple_joint_mounts) is not bool:
            raise ConfigError(
                "thermal.couple_joint_mounts must be a boolean",
                location="thermal.couple_joint_mounts",
            )
        if type(self.allow_extrapolated_cte) is not bool:
            raise ConfigError(
                "thermal.allow_extrapolated_cte must be a boolean",
                location="thermal.allow_extrapolated_cte",
            )
        object.__setattr__(self, "reference_temp_c", reference)
        object.__setattr__(self, "temperature_uncertainty_c", uncertainty)
        object.__setattr__(self, "temperatures_c", tuple(sorted(temps)))

    def to_dict(self) -> dict[str, Any]:
        return {
            "reference_temp_c": self.reference_temp_c,
            "temperatures_c": list(self.temperatures_c),
            "temperature_uncertainty_c": self.temperature_uncertainty_c,
            "couple_joint_mounts": self.couple_joint_mounts,
            "allow_extrapolated_cte": self.allow_extrapolated_cte,
        }


def _material_from_mapping(
    raw: Any,
    *,
    key: str,
    name: str,
    category: str,
    location: str,
    notes: str = "",
) -> MaterialSpec:
    if not isinstance(raw, Mapping):
        raise ConfigError(
            f"{location} must be a material name or a custom material mapping",
            location=location,
        )
    unknown = sorted(set(raw) - CUSTOM_MATERIAL_KEYS)
    if unknown:
        raise ConfigError(f"unknown key(s) in {location}: {', '.join(unknown)}", location=location)
    for required in ("cte_per_k", "cte_uncertainty_per_k"):
        if required not in raw:
            raise ConfigError(f"{location}.{required} is required", location=f"{location}.{required}")
    window = raw.get("valid_temp_c")
    result: tuple[float, float] | None = None
    if "valid_temp_c" in raw:
        if not isinstance(window, (list, tuple)) or len(window) != 2:
            raise ConfigError(
                f"{location}.valid_temp_c must contain [min_c, max_c]", location=f"{location}.valid_temp_c"
            )
        lo = _temperature(window[0], f"{location}.valid_temp_c[0]")
        hi = _temperature(window[1], f"{location}.valid_temp_c[1]")
        if not lo < hi:
            raise ConfigError(
                f"{location}.valid_temp_c lower bound must be below upper bound",
                location=f"{location}.valid_temp_c",
            )
        result = (lo, hi)
    cte = _finite_number(raw["cte_per_k"], f"{location}.cte_per_k")
    uncertainty = _finite_number(raw["cte_uncertainty_per_k"], f"{location}.cte_uncertainty_per_k")
    return MaterialSpec(
        key=key,
        name=name,
        category=category,
        cte_per_k=cte,
        cte_uncertainty_per_k=uncertainty,
        valid_temp_c=result,
        notes=notes,
    )


def parse_material_catalogue(raw: Any) -> dict[str, MaterialSpec]:
    """Parse an optional root ``materials`` mapping of custom material entries."""
    if not isinstance(raw, Mapping):
        raise ConfigError(
            "materials must be a mapping of names to custom material definitions",
            location="materials",
        )
    catalogue: dict[str, MaterialSpec] = {}
    for key, value in raw.items():
        if (
            not isinstance(key, str)
            or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,63}", key)
            or key.lower() in {existing.lower() for existing in catalogue}
        ):
            raise ConfigError("Invalid or duplicate material identifier", location="materials")
        if key in BUILTIN_MATERIALS:
            raise ConfigError(
                f"custom material key '{key}' collides with a built-in material",
                location=f"materials.{key}",
            )
        catalogue[key] = _material_from_mapping(
            value,
            key=key,
            name=key,
            category="custom",
            location=f"materials.{key}",
        )
    return catalogue


def resolve_material(
    raw: Any,
    catalogue: Mapping[str, MaterialSpec] | None = None,
    *,
    fallback_key: str = "inline_material",
    location: str = "material",
) -> MaterialSpec:
    """Resolve a preset name, catalogue key or inline custom material mapping."""
    custom = catalogue or {}
    if isinstance(raw, str):
        if raw in BUILTIN_MATERIALS:
            return BUILTIN_MATERIALS[raw]
        if raw in custom:
            return custom[raw]
        known = sorted({*BUILTIN_MATERIALS, *custom})
        raise ConfigError(
            f"{location} references unknown material '{raw}'; known materials: {', '.join(known)}",
            location=location,
        )
    return _material_from_mapping(
        raw,
        key=fallback_key,
        name=fallback_key,
        category="custom",
        location=location,
    )


BUILTIN_MATERIALS: dict[str, MaterialSpec] = {
    "al_6061_t6": MaterialSpec(
        key="al_6061_t6",
        name="Aluminium 6061-T6",
        category="alloy",
        cte_per_k=23.6e-6,
        cte_uncertainty_per_k=0.5e-6,
        valid_temp_c=(-60.0, 200.0),
        notes=(
            "Artificial aging over-tempers around 175-200 degC; verify temper after exposure. "
            "CTE 23.6e-6/K is the Kaiser Aluminum 6061 typical linear value over 20-100 degC. "
            "The +/-0.5e-6/K allowance and the -60 to 200 degC catalogue window are unsourced."
        ),
        cte_status="sourced",
        cte_source="Kaiser Aluminum, Sheet Coil & Plate Alloy 6061 Technical Data, Rev. 05/06",
        cte_source_temp="20-100 degC",
    ),
    "aisi_304": MaterialSpec(
        key="aisi_304",
        name="AISI 304 stainless steel",
        category="alloy",
        cte_per_k=17.2e-6,
        cte_uncertainty_per_k=0.4e-6,
        valid_temp_c=(-100.0, 400.0),
        notes=(
            "Austenitic stainless steel; sensitisation and oxidation limits apply outside the window. "
            "CTE 17.2e-6/K is the Columbus Stainless typical mean value for 304/304L over 0-100 degC, "
            "given as a guideline. BS EN 10088-1, as summarized by BSSA, lists 16.0e-6/K for 304 "
            "over 20-100 degC. The +/-0.4e-6/K allowance and the -100 to 400 degC catalogue window "
            "are unsourced."
        ),
        cte_status="sourced",
        cte_source="Columbus Stainless, Cr-Ni Austenitic stainless steel datasheet",
        cte_source_temp="0-100 degC",
    ),
    "aisi_316l": MaterialSpec(
        key="aisi_316l",
        name="AISI 316L stainless steel",
        category="alloy",
        cte_per_k=16.0e-6,
        cte_uncertainty_per_k=0.4e-6,
        valid_temp_c=(-100.0, 400.0),
        notes=(
            "Low-carbon austenitic grade suitable for the shutter shaft and general hot-stage hardware. "
            "CTE 16.0e-6/K is the Industeel UR 316L typical interval value over 20-100 degC. "
            "The +/-0.4e-6/K allowance and the -100 to 400 degC catalogue window are unsourced."
        ),
        cte_status="sourced",
        cte_source="Industeel / ArcelorMittal, UR 316L datasheet",
        cte_source_temp="20-100 degC",
    ),
    "ti_6al_4v": MaterialSpec(
        key="ti_6al_4v",
        name="Ti-6Al-4V titanium alloy",
        category="alloy",
        cte_per_k=8.6e-6,
        cte_uncertainty_per_k=0.3e-6,
        valid_temp_c=(-100.0, 350.0),
        notes=(
            "Alpha-beta titanium alloy; CTE is weakly anisotropic and texture dependent. "
            "CTE 8.6e-6/K is the Maher Ltd typical mean value over 20-100 degC. "
            "The +/-0.3e-6/K allowance and the -100 to 350 degC catalogue window are unsourced."
        ),
        cte_status="sourced",
        cte_source="Maher Ltd, Titanium 6Al-4V Data Sheet, Rev 01, 11/02/2020",
        cte_source_temp="20-100 degC",
    ),
    "invar_36": MaterialSpec(
        key="invar_36",
        name="Invar 36 low-expansion alloy",
        category="low_expansion_alloy",
        cte_per_k=1.2e-6,
        cte_uncertainty_per_k=0.3e-6,
        valid_temp_c=(-60.0, 180.0),
        notes=(
            "Low-expansion iron-nickel alloy; Curie inflection degrades dimensional "
            "stability above about 180-230 degC. Catalogue CTE 1.2e-6/K is unsourced. "
            "Carpenter Technology Invar 36 datasheet v 07-25 lists mean CTE 1.30e-6/K to 93 degC. "
            "Aperam Alloys Imphy Invar strip datasheet (June 2012) guarantees linear CTE "
            "<= 1.5e-6/K over 20-100 degC. Neither source states 1.2e-6/K. "
            "The +/-0.3e-6/K allowance and the -60 to 180 degC catalogue window are unsourced."
        ),
        cte_status="unsourced",
        uncertainty_status="unsourced",
        window_status="unsourced",
    ),
    "alumina_995": MaterialSpec(
        key="alumina_995",
        name="Alumina 99.5% ceramic",
        category="ceramic",
        cte_per_k=7.2e-6,
        cte_uncertainty_per_k=0.3e-6,
        valid_temp_c=(-100.0, 600.0),
        notes=(
            "Dense polycrystalline alumina; CTE varies slightly with purity and porosity. "
            "CTE 7.2e-6/K matches Kyocera Fineceramics AO479S (>=99.5% alumina) typical linear "
            "expansion over 40-400 degC. Other 99.5% grades publish different typical values. "
            "The +/-0.3e-6/K allowance and the -100 to 600 degC catalogue window are unsourced."
        ),
        cte_status="sourced",
        cte_source="Kyocera Fineceramics Europe, AO479S (>= 99.5%) datasheet, 2023.04.03",
        cte_source_temp="40-400 degC",
    ),
    "sic_sintered": MaterialSpec(
        key="sic_sintered",
        name="Sintered silicon carbide",
        category="ceramic",
        cte_per_k=4.0e-6,
        cte_uncertainty_per_k=0.2e-6,
        valid_temp_c=(-100.0, 800.0),
        notes=(
            "Sintered SiC ceramic with high stiffness and low thermal expansion. "
            "CTE 4.0e-6/K is the Calix Ceramic Solutions CALSIC S typical value over 20-1000 degC. "
            "The +/-0.2e-6/K allowance and the -100 to 800 degC catalogue window are unsourced."
        ),
        cte_status="sourced",
        cte_source="Calix Ceramic Solutions, CALSIC S Sintered Silicon Carbide Typical Physical Properties",
        cte_source_temp="20-1000 degC",
    ),
    "peek_unfilled": MaterialSpec(
        key="peek_unfilled",
        name="Unfilled PEEK polymer",
        category="polymer",
        cte_per_k=47.0e-6,
        cte_uncertainty_per_k=3.0e-6,
        valid_temp_c=(-40.0, 140.0),
        notes=(
            "Semi-crystalline polymer; glass transition around 143 degC causes a sharp "
            "CTE and modulus change. CTE 47e-6/K is the Victrex 450G ASTM D696 value below Tg "
            "in the Victrex CMP retaining-ring brochure. The March 2026 Victrex 450G datasheet "
            "lists ISO 11359-2 CLTE of 45 ppm/K along flow and 55 ppm/K average below 143 degC. "
            "The +/-3e-6/K allowance and the -40 to 140 degC catalogue window are unsourced."
        ),
        cte_status="sourced",
        cte_source="Victrex, VICTREX PEEK polymer for CMP retaining rings, material properties of 450G",
        cte_source_temp="below Tg (143 degC)",
    ),
}


def temperature_tag(temp_c: float) -> str:
    """Filesystem-safe deterministic tag for a temperature directory."""
    text = repr(float(temp_c)).removesuffix(".0")
    if text.startswith("-"):
        text = "m" + text[1:]
    return text.replace(".", "_")


def is_temperature_in_window(spec: MaterialSpec, temp_c: float) -> bool:
    if spec.valid_temp_c is None:
        return True
    lo, hi = spec.valid_temp_c
    return lo <= temp_c <= hi


def extrapolation_warning(spec: MaterialSpec, temp_c: float) -> str:
    assert spec.valid_temp_c is not None
    lo, hi = spec.valid_temp_c
    return (
        f"CTE extrapolation: {spec.key} ({spec.name}) is evaluated at {temp_c:g} degC "
        f"outside its validated window [{lo:g}, {hi:g}] degC and was permitted by allow_extrapolated_cte."
    )


def check_temperature_windows(
    materials: Mapping[str, MaterialSpec],
    temperatures_c: tuple[float, ...],
    *,
    allow_extrapolated_cte: bool,
) -> list[str]:
    """Return extrapolation warnings or raise when an out-of-window case is forbidden."""
    warnings: list[str] = []
    for key in sorted(materials):
        spec = materials[key]
        if spec.valid_temp_c is None:
            continue
        lo, hi = spec.valid_temp_c
        for temp_c in temperatures_c:
            if lo <= temp_c <= hi:
                continue
            if not allow_extrapolated_cte:
                detail = f"; {spec.notes}" if spec.notes else ""
                raise ConfigError(
                    f"material {spec.key} ({spec.name}) is used at {temp_c:g} degC outside its "
                    f"validated CTE window [{lo:g}, {hi:g}] degC{detail}",
                    location="thermal.temperatures_c",
                    remediation=(
                        "choose a temperature inside the validated material window, select a "
                        "suitable high-temperature material, or explicitly opt in with "
                        "thermal.allow_extrapolated_cte: true"
                    ),
                )
            warnings.append(extrapolation_warning(spec, temp_c))
    return warnings


def thermal_strain(spec: MaterialSpec, temperature_c: float, reference_temp_c: float) -> float:
    """Linear free-expansion strain ``alpha * (T - T_ref)``."""
    return spec.cte_per_k * (float(temperature_c) - float(reference_temp_c))


def thermal_scale(spec: MaterialSpec, temperature_c: float, reference_temp_c: float) -> float:
    """Uniform scale factor ``s = 1 + alpha * delta_T`` with physical guard."""
    delta_t = float(temperature_c) - float(reference_temp_c)
    scale = 1.0 + spec.cte_per_k * delta_t
    if not math.isfinite(scale) or not (SCALE_MIN < scale < SCALE_MAX):
        raise ConfigError(
            f"thermal scale factor s={scale:g} for material {spec.key} at {temperature_c:g} degC "
            f"(reference {reference_temp_c:g} degC, delta_T={delta_t:g} K) is outside the "
            f"supported free-expansion guard ({SCALE_MIN:g}, {SCALE_MAX:g})",
            location="thermal.temperatures_c",
            remediation=(
                "use a moderate temperature range or check the material CTE and reference temperature"
            ),
        )
    return scale


def characteristic_length_mm(
    aabb_mm: tuple[float, float, float, float, float, float],
    anchor_mm: tuple[float, float, float],
) -> float:
    """Maximum distance from the thermal anchor to the part's AABB envelope."""
    xmin, ymin, zmin, xmax, ymax, zmax = aabb_mm
    ax, ay, az = anchor_mm
    best = 0.0
    for x in (xmin, xmax):
        for y in (ymin, ymax):
            for z in (zmin, zmax):
                best = max(best, math.dist((x, y, z), (ax, ay, az)))
    return best


def thermal_uncertainty_mm(
    spec: MaterialSpec,
    temperature_c: float,
    reference_temp_c: float,
    temperature_uncertainty_c: float,
    characteristic_length: float,
) -> float:
    """Conservative displacement allowance from CTE and temperature uncertainty.

    ``a_th = L_char * (|delta_T| * delta_alpha + |alpha| * delta_T_uncertainty)``.
    """
    delta_t = abs(float(temperature_c) - float(reference_temp_c))
    value = float(characteristic_length) * (
        delta_t * spec.cte_uncertainty_per_k + abs(spec.cte_per_k) * float(temperature_uncertainty_c)
    )
    if not math.isfinite(value) or value < 0.0:
        raise ConfigError("thermal uncertainty calculation produced an invalid value", location="thermal")
    return value


def scale_aabb_about_anchor(
    aabb_mm: tuple[float, float, float, float, float, float],
    anchor_mm: tuple[float, float, float],
    factor: float,
) -> tuple[float, float, float, float, float, float]:
    """Enclosing AABB of the scaled axis-aligned box about the anchor."""
    xmin, ymin, zmin, xmax, ymax, zmax = aabb_mm
    ax, ay, az = anchor_mm
    xs = [ax + factor * (x - ax) for x in (xmin, xmax)]
    ys = [ay + factor * (y - ay) for y in (ymin, ymax)]
    zs = [az + factor * (z - az) for z in (zmin, zmax)]
    return (min(xs), min(ys), min(zs), max(xs), max(ys), max(zs))


def parse_thermal_environment(raw: Any) -> ThermalEnvironment:
    """Parse and validate the optional root ``thermal`` mapping."""
    if not isinstance(raw, Mapping):
        raise ConfigError("thermal must be a mapping", location="thermal")
    allowed = {
        "reference_temp_c",
        "temperatures_c",
        "temperature_uncertainty_c",
        "couple_joint_mounts",
        "allow_extrapolated_cte",
    }
    unknown = sorted(set(raw) - allowed)
    if unknown:
        raise ConfigError(f"unknown key(s) in thermal: {', '.join(unknown)}", location="thermal")
    temps_raw = raw.get("temperatures_c")
    if not isinstance(temps_raw, (list, tuple)):
        raise ConfigError(
            "thermal.temperatures_c must be a non-empty list of numbers", location="thermal.temperatures_c"
        )
    reference = raw.get("reference_temp_c", DEFAULT_REFERENCE_TEMP_C)
    uncertainty = raw.get("temperature_uncertainty_c", 0.0)
    coupling = raw.get("couple_joint_mounts", False)
    extrapolate = raw.get("allow_extrapolated_cte", False)
    return ThermalEnvironment(
        reference_temp_c=_finite_number(reference, "thermal.reference_temp_c"),
        temperatures_c=tuple(
            _finite_number(v, f"thermal.temperatures_c[{i}]") for i, v in enumerate(temps_raw)
        ),
        temperature_uncertainty_c=_finite_number(uncertainty, "thermal.temperature_uncertainty_c"),
        couple_joint_mounts=coupling,
        allow_extrapolated_cte=extrapolate,
    )
