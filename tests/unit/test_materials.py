"""Pure thermo-mechanical material and mechanism parsing tests."""

from __future__ import annotations

import math
import shutil
from pathlib import Path
from typing import Any

import pytest
import yaml

from sweepgauge import ConfigError, analyze_thermal_assembly, load_assembly
from sweepgauge.materials import (
    BUILTIN_MATERIALS,
    CTE_MAX_PER_K,
    CTE_MIN_PER_K,
    MaterialSpec,
    ThermalEnvironment,
    characteristic_length_mm,
    check_temperature_windows,
    is_temperature_in_window,
    parse_material_catalogue,
    parse_thermal_environment,
    resolve_material,
    scale_aabb_about_anchor,
    temperature_tag,
    thermal_scale,
    thermal_strain,
    thermal_uncertainty_mm,
)

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests" / "fixtures" / "freecad-1.1.4" / "pin.step"
OTHER = ROOT / "tests" / "fixtures" / "freecad-1.1.4" / "obstacle.step"


def _manifest(tmp_path: Path, **overrides: Any) -> Path:
    shutil.copy(FIXTURE, tmp_path / "pin.step")
    shutil.copy(OTHER, tmp_path / "other.step")
    document: dict[str, Any] = {
        "schema_version": 2,
        "name": "ThermalUnit",
        "units": "mm",
        "parts": [
            {
                "id": "Base",
                "file": "pin.step",
                "joint": {"kind": "fixed"},
                "material": "invar_36",
                "thermal_anchor_mm": [0, 0, 0],
            },
            {
                "id": "Arm",
                "parent": "Base",
                "file": "other.step",
                "joint": {
                    "kind": "revolute",
                    "axis": [0, 0, 1],
                    "origin_mm": [10, 0, 0],
                    "values_deg": [0, 90],
                },
                "material": "al_6061_t6",
            },
        ],
        "sampling": {"max_depth": 4, "max_poses_per_pair": 33},
        "checks": {
            "min_clearance_mm": 0.1,
            "numerical_allowance_mm": 0.001,
            "contact_band_mm": 0.0005,
            "volume_tolerance_mm3": 1e-9,
        },
        "thermal": {
            "reference_temp_c": 20.0,
            "temperatures_c": [20.0, 95.0, 170.0],
            "temperature_uncertainty_c": 2.0,
            "couple_joint_mounts": True,
        },
    }
    document.update(overrides)
    path = tmp_path / "check.yaml"
    path.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
    return path


def test_materials_module_has_no_ocp_dependency() -> None:
    for module in ("adaptive", "sampling", "materials"):
        import ast

        tree = ast.parse((ROOT / "src" / "sweepgauge" / f"{module}.py").read_text(encoding="utf8"))
        imports = (node for node in ast.walk(tree) if isinstance(node, (ast.ImportFrom, ast.Import)))
        assert all("OCP" not in ast.unparse(node) for node in imports)
    source = (ROOT / "src" / "sweepgauge" / "materials.py").read_text(encoding="utf-8")
    assert "OCP" not in source.replace("no OpenCASCADE dependency", "")
    assert "OCP" not in (ROOT / "src" / "sweepgauge" / "thermal.py").read_text(encoding="utf-8")


def test_builtin_material_catalogue_is_exact() -> None:
    assert set(BUILTIN_MATERIALS) == {
        "al_6061_t6",
        "aisi_304",
        "aisi_316l",
        "ti_6al_4v",
        "invar_36",
        "alumina_995",
        "sic_sintered",
        "peek_unfilled",
    }
    expected = {
        "al_6061_t6": ("alloy", 23.6e-6, 0.5e-6, (-60.0, 200.0)),
        "aisi_304": ("alloy", 17.2e-6, 0.4e-6, (-100.0, 400.0)),
        "aisi_316l": ("alloy", 16.0e-6, 0.4e-6, (-100.0, 400.0)),
        "ti_6al_4v": ("alloy", 8.6e-6, 0.3e-6, (-100.0, 350.0)),
        "invar_36": ("low_expansion_alloy", 1.2e-6, 0.3e-6, (-60.0, 180.0)),
        "alumina_995": ("ceramic", 7.2e-6, 0.3e-6, (-100.0, 600.0)),
        "sic_sintered": ("ceramic", 4.0e-6, 0.2e-6, (-100.0, 800.0)),
        "peek_unfilled": ("polymer", 47.0e-6, 3.0e-6, (-40.0, 140.0)),
    }
    for key, (category, cte, uncertainty, window) in expected.items():
        spec = BUILTIN_MATERIALS[key]
        assert spec.key == key
        assert spec.name and spec.notes
        assert spec.category == category
        assert spec.cte_per_k == pytest.approx(cte)
        assert spec.cte_uncertainty_per_k == pytest.approx(uncertainty)
        assert spec.valid_temp_c == window
    assert "over-temper" in BUILTIN_MATERIALS["al_6061_t6"].notes.lower()
    assert "curie" in BUILTIN_MATERIALS["invar_36"].notes.lower()
    assert "143" in BUILTIN_MATERIALS["peek_unfilled"].notes
    for spec in BUILTIN_MATERIALS.values():
        assert spec.uncertainty_status == "unsourced"
        assert spec.window_status == "unsourced"
        payload = spec.to_dict()
        assert payload["uncertainty_status"] == "unsourced"
        assert payload["window_status"] == "unsourced"
        if spec.key == "invar_36":
            assert spec.cte_status == "unsourced"
            assert spec.cte_source == ""
            assert spec.cte_source_temp == ""
        else:
            assert spec.cte_status == "sourced"
            assert spec.cte_source
            assert spec.cte_source_temp
            assert "unsourced" in spec.notes.lower()


def _spec_kwargs(**extra: Any) -> dict[str, Any]:
    return {"key": "k", "name": "x", "category": "c", "cte_per_k": 1e-6, "cte_uncertainty_per_k": 0, **extra}


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        (_spec_kwargs(key=""), "key"),
        (_spec_kwargs(cte_per_k=CTE_MAX_PER_K + 1e-6), "guard"),
        (_spec_kwargs(cte_per_k=CTE_MIN_PER_K - 1e-6), "guard"),
        (_spec_kwargs(cte_uncertainty_per_k=-1e-6), "nonnegative"),
        (_spec_kwargs(valid_temp_c=(20.0, 20.0)), "below"),
        (_spec_kwargs(cte_per_k=math.nan), "finite"),
    ],
)
def test_material_spec_guards(kwargs: dict[str, Any], message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        MaterialSpec(**kwargs)


def test_material_resolution_and_catalogue() -> None:
    assert resolve_material("al_6061_t6").key == "al_6061_t6"
    custom = resolve_material(
        {"cte_per_k": 12e-6, "cte_uncertainty_per_k": 1e-6, "valid_temp_c": [-20, 80]},
        fallback_key="p1",
    )
    assert custom.key == "p1" and custom.category == "custom" and custom.valid_temp_c == (-20.0, 80.0)
    assert custom.to_dict()["valid_temp_c"] == [-20.0, 80.0]
    catalogue = parse_material_catalogue({"carbon": {"cte_per_k": 2e-6, "cte_uncertainty_per_k": 0.5e-6}})
    assert set(catalogue) == {"carbon"}
    assert resolve_material("carbon", catalogue).key == "carbon"
    with pytest.raises(ConfigError, match="unknown material"):
        resolve_material("missing")
    with pytest.raises(ConfigError, match="collides"):
        parse_material_catalogue({"al_6061_t6": {"cte_per_k": 1e-6, "cte_uncertainty_per_k": 0}})
    with pytest.raises(ConfigError, match="unknown key"):
        resolve_material({"cte_per_k": 1e-6, "cte_uncertainty_per_k": 0, "extra": 1})
    with pytest.raises(ConfigError, match="required"):
        resolve_material({"cte_per_k": 1e-6})
    with pytest.raises(ConfigError, match="lower bound"):
        resolve_material({"cte_per_k": 1e-6, "cte_uncertainty_per_k": 0, "valid_temp_c": [50, 10]})


def test_thermal_environment_validation_and_windows() -> None:
    env = parse_thermal_environment(
        {
            "reference_temp_c": 20,
            "temperatures_c": [170, 20, 95],
            "temperature_uncertainty_c": 2,
            "couple_joint_mounts": True,
            "allow_extrapolated_cte": False,
        }
    )
    assert env.temperatures_c == (20.0, 95.0, 170.0)
    assert env.reference_temp_c == 20.0 and env.temperature_uncertainty_c == 2.0
    assert env.couple_joint_mounts is True and env.allow_extrapolated_cte is False
    with pytest.raises(ConfigError, match="at least one"):
        ThermalEnvironment(temperatures_c=())
    with pytest.raises(ConfigError, match="duplicate"):
        ThermalEnvironment(temperatures_c=(20, 20))
    with pytest.raises(ConfigError, match="nonnegative"):
        ThermalEnvironment(temperatures_c=(20,), temperature_uncertainty_c=-1)
    with pytest.raises(ConfigError, match="boolean"):
        ThermalEnvironment(temperatures_c=(20,), couple_joint_mounts=1)  # type: ignore[arg-type]
    with pytest.raises(ConfigError, match="absolute zero"):
        ThermalEnvironment(temperatures_c=(-274,))
    with pytest.raises(ConfigError, match="unknown key"):
        parse_thermal_environment({"temperatures_c": [20], "extra": 1})

    invar = BUILTIN_MATERIALS["invar_36"]
    peek = BUILTIN_MATERIALS["peek_unfilled"]
    assert is_temperature_in_window(invar, 180.0)
    assert not is_temperature_in_window(invar, 260.0)
    assert not is_temperature_in_window(peek, 190.0)
    with pytest.raises(ConfigError, match="Curie"):
        check_temperature_windows({"invar_36": invar}, (260.0,), allow_extrapolated_cte=False)
    warnings = check_temperature_windows({"invar_36": invar}, (260.0,), allow_extrapolated_cte=True)
    assert len(warnings) == 1 and "CTE extrapolation" in warnings[0] and "260" in warnings[0]
    assert check_temperature_windows({"invar_36": invar}, (170.0,), allow_extrapolated_cte=False) == []


def test_thermal_arithmetic_guards_and_uncertainty() -> None:
    spec = BUILTIN_MATERIALS["al_6061_t6"]
    assert thermal_strain(spec, 170.0, 20.0) == pytest.approx(23.6e-6 * 150.0)
    assert thermal_scale(spec, 170.0, 20.0) == pytest.approx(1.0 + 23.6e-6 * 150.0)
    assert thermal_scale(spec, 20.0, 20.0) == 1.0
    assert characteristic_length_mm((0, 0, 0, 2, 0, 0), (0, 0, 0)) == pytest.approx(2.0)
    assert characteristic_length_mm((-1, -1, -1, 1, 1, 1), (0, 0, 0)) == pytest.approx(math.sqrt(3))
    A = scale_aabb_about_anchor((1, 2, 3, 5, 6, 7), (0, 0, 0), 2.0)
    assert A == (2.0, 4.0, 6.0, 10.0, 12.0, 14.0)
    B = scale_aabb_about_anchor((1, 2, 3, 5, 6, 7), (1, 2, 3), 2.0)
    assert B == (1.0, 2.0, 3.0, 9.0, 10.0, 11.0)
    allowance = thermal_uncertainty_mm(spec, 170.0, 20.0, 2.0, 100.0)
    expected = 100.0 * (150.0 * 0.5e-6 + 23.6e-6 * 2.0)
    assert allowance == pytest.approx(expected)
    assert temperature_tag(20.0) == "20"
    assert temperature_tag(-20.0) == "m20"
    assert temperature_tag(20.5) == "20_5"
    assert temperature_tag(20.000001) != temperature_tag(20.0)

    hot = MaterialSpec("h", "Hot", "test", 500e-6, 0.0, None)
    with pytest.raises(ConfigError, match="guard"):
        thermal_scale(hot, 1020.0, 20.0)
    with pytest.raises(ConfigError, match="guard"):
        thermal_scale(hot, -1000.0, 20.0)
    cold = MaterialSpec("c", "Cold", "test", 400e-6, 0.0, None)
    assert thermal_scale(cold, -20.0, 20.0) == pytest.approx(0.984)


def test_manifest_parses_materials_thermal_and_joint_coupling(tmp_path: Path) -> None:
    path = _manifest(tmp_path)
    model = load_assembly(path)
    assert model.thermal is not None
    assert model.thermal.temperatures_c == (20.0, 95.0, 170.0)
    assert model.thermal.couple_joint_mounts is True
    by_id = {link.part.id: link for link in model.links}
    assert by_id["Base"].material is not None and by_id["Base"].material.key == "invar_36"
    assert by_id["Arm"].material is not None and by_id["Arm"].material.key == "al_6061_t6"
    origins = model.thermal_joint_origins({"Base": 1.2, "Arm": 1.5})
    assert origins["Arm"] == pytest.approx((12.0, 0.0, 0.0))
    plain = model.transforms(0.5)
    shifted = model.transforms(0.5, joint_origins=origins)
    # 45 degrees about x=12 instead of x=10 moves the rotation translation.
    assert plain["Arm"][0][3] == pytest.approx(10.0 - 10.0 * math.cos(math.radians(45)))
    assert shifted["Arm"][0][3] == pytest.approx(12.0 - 12.0 * math.cos(math.radians(45)))

    # Anchor offsets use the parent part's anchor in the zero-pose frame.
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    raw["parts"][0]["thermal_anchor_mm"] = [5, 0, 0]
    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    model2 = load_assembly(path)
    assert model2.thermal_joint_origins({"Base": 1.2, "Arm": 1.0})["Arm"] == pytest.approx((11.0, 0.0, 0.0))

    # Inline custom material and root custom catalogue key.
    raw["materials"] = {"mystery": {"cte_per_k": 3e-6, "cte_uncertainty_per_k": 0.2e-6}}
    raw["parts"][1]["material"] = "mystery"
    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    model3 = load_assembly(path)
    assert {link.part.id: link.material.key for link in model3.links if link.material}["Arm"] == "mystery"
    raw["parts"][1]["material"] = {"cte_per_k": 4e-6, "cte_uncertainty_per_k": 0.1e-6}
    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    model4 = load_assembly(path)
    assert {link.part.id: link.material.key for link in model4.links if link.material}["Arm"] == "Arm_inline"


def test_manifest_rejects_missing_material_or_bad_anchor(tmp_path: Path) -> None:
    path = _manifest(tmp_path)
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    raw["parts"][0].pop("material")
    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    with pytest.raises(ConfigError, match="material for every part"):
        load_assembly(path)
    raw = yaml.safe_load(_manifest(tmp_path).read_text(encoding="utf-8"))
    raw["parts"][0]["thermal_anchor_mm"] = [0, 0]
    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    with pytest.raises(ConfigError):
        load_assembly(path)


def test_out_of_window_analysis_fails_fast_with_override_disclosure(tmp_path: Path) -> None:
    path = _manifest(
        tmp_path,
        thermal={"reference_temp_c": 20.0, "temperatures_c": [260.0], "temperature_uncertainty_c": 2.0},
    )
    # Invar window ends at 180 degC; default thermal screening must refuse the case.
    with pytest.raises(ConfigError, match="outside its validated CTE window"):
        analyze_thermal_assembly(path)
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    raw["thermal"]["allow_extrapolated_cte"] = True
    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    # The override passes the domain guard; analysis may proceed only with
    # geometry support, so inspect the same guard path directly without OCP.
    model = load_assembly(path)
    materials = {link.material.key: link.material for link in model.links if link.material}
    warnings = check_temperature_windows(materials, (260.0,), allow_extrapolated_cte=True)
    assert warnings and any("invar_36" in warning for warning in warnings)
