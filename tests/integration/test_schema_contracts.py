"""Contract tests for the four shipped JSON Schemas against real outputs."""

from __future__ import annotations

import copy
import json
import math
import shutil
from pathlib import Path
from typing import Any

import jsonschema
import pytest
import yaml
from conftest import run_cli

from sweepgauge import compare_assemblies, import_assembly
from sweepgauge.config import load_config
from sweepgauge.examples import generate_example
from sweepgauge.geometry.occt import available

pytestmark = pytest.mark.skipif(not available(), reason="OCCT backend unavailable")

ROOT = Path(__file__).resolve().parents[2]
ADVISORY_NOTE = "RSS is informational only; additive worst-case bounds gate screening."


def _load_schema(name: str) -> dict[str, Any]:
    return json.loads((ROOT / "schemas" / f"{name}.json").read_text(encoding="utf-8"))


SCHEMAS = {
    name: _load_schema(name) for name in ("config-v1", "result-v1", "assembly-v2", "assembly-comparison-v2")
}


def _violates(document: Any, schema_name: str) -> None:
    schema = SCHEMAS[schema_name]
    jsonschema.Draft202012Validator.check_schema(schema)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(document, schema)


def _validate(document: Any, schema_name: str) -> None:
    schema = SCHEMAS[schema_name]
    jsonschema.Draft202012Validator.check_schema(schema)
    jsonschema.validate(document, schema)


def _variant(src: Path, out: Path, mutate: Any) -> Path:
    out.mkdir(parents=True)
    for step in src.glob("*.step"):
        shutil.copy(step, out / step.name)
    raw = yaml.safe_load((src / "check.yaml").read_text(encoding="utf-8"))
    mutate(raw)
    path = out / "check.yaml"
    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    return path


@pytest.fixture(scope="module")
def cell(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("schema_cell")
    generate_example("cell", folder)
    return folder


@pytest.fixture(scope="module")
def comparison_review(
    tmp_path_factory: pytest.TempPathFactory,
) -> tuple[Path, dict[str, Any]]:
    bench = ROOT / "benchmarks" / "realworld"
    base = tmp_path_factory.mktemp("schema_comparison")
    out = base / "review"
    _doc, _text, code = compare_assemblies(
        bench / "cylinder_clvis" / "check.yaml",
        bench / "cylinder_clvis_fixed" / "check.yaml",
        out=out,
    )
    assert code == 0
    return out, json.loads((out / "comparison.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("name", sorted(SCHEMAS))
def test_shipped_schemas_are_valid_draft_2020_12(name: str) -> None:
    jsonschema.Draft202012Validator.check_schema(SCHEMAS[name])


@pytest.mark.parametrize(
    ("example", "filename"),
    [
        ("rotor", "check.yaml"),
        ("hinge", "check.yaml"),
        ("hinge", "revised.yaml"),
        ("slider", "check.yaml"),
        ("slider", "clear.yaml"),
        ("slider", "threshold.yaml"),
        ("control", "check.yaml"),
    ],
)
def test_config_v1_accepts_example_configs(examples: dict[str, Path], example: str, filename: str) -> None:
    path = examples[example] / filename
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    _validate(raw, "config-v1")
    _validate(load_config(path).normalized(), "config-v1")


def test_config_v1_rejects_contract_violations(examples: dict[str, Path]) -> None:
    base = yaml.safe_load((examples["rotor"] / "check.yaml").read_text(encoding="utf-8"))
    mutations = [
        lambda doc: doc.update(schema_version=2),
        lambda doc: doc.update(unexpected=True),
        lambda doc: doc["moving"].update(file="../escape.step"),
        lambda doc: doc["checks"].pop("required_gap_mm"),
        lambda doc: doc["sampling"].update(max_evaluations=2),
    ]
    for mutate in mutations:
        doc = copy.deepcopy(base)
        mutate(doc)
        _violates(doc, "config-v1")


def test_minimum_clearance_alias_across_contracts(examples, cell, tmp_path) -> None:
    def set_zero(doc):
        doc["checks"].pop("required_gap_mm")
        doc["checks"]["min_clearance_mm"] = 0

    path = _variant(examples["control"], tmp_path / "zero", set_zero)
    checked = run_cli("check", str(path), "--out", str(tmp_path / "result"), "--json")
    assert checked.returncode == 0, checked.stdout
    result = json.loads(checked.stdout)
    manifest = yaml.safe_load((cell / "check.yaml").read_text(encoding="utf-8"))
    set_zero(manifest)
    for doc, section, schema in (
        (result["config"], "checks", "config-v1"),
        (result, "policy", "result-v1"),
        (manifest, "checks", "assembly-v2"),
    ):
        assert doc[section]["min_clearance_mm"] == 0
        _validate(doc, schema)
        for invalid in ({"min_clearance_mm": -1}, {"required_gap_mm": 0.1}):
            bad = copy.deepcopy(doc)
            bad[section].update(invalid)
            _violates(bad, schema)


def test_result_v1_accepts_fail_screened_unresolved_and_sampled_only(
    examples: dict[str, Path], tmp_path: Path
) -> None:
    unresolved = _variant(
        examples["control"],
        tmp_path / "unresolved_src",
        lambda doc: doc["sampling"].update(max_evaluations=3),
    )

    def uniform_one(doc: dict[str, Any]) -> None:
        doc["sampling"] = {"mode": "uniform", "intervals": 1, "max_evaluations": 3}

    sampled = _variant(examples["rotor"], tmp_path / "sampled_src", uniform_one)
    cases = [
        ("FAIL", 1, examples["rotor"] / "check.yaml"),
        ("SCREENED_UNDER_ASSUMPTIONS", 0, examples["control"] / "check.yaml"),
        ("UNRESOLVED", 3, unresolved),
        ("SAMPLED_ONLY", 3, sampled),
    ]
    for index, (status, code, config) in enumerate(cases):
        out = tmp_path / f"result_{index}"
        proc = run_cli("check", str(config), "--out", str(out), "--json")
        assert proc.returncode == code, (status, proc.stdout, proc.stderr)
        doc = json.loads((out / "result.json").read_text(encoding="utf-8"))
        assert doc["result"]["status"] == status
        assert doc["result"]["exit_code"] == code
        assert json.loads(proc.stdout) == doc
        _validate(doc, "result-v1")
        _validate(doc["config"], "config-v1")


def test_result_v1_rejects_contract_violations(examples: dict[str, Path], tmp_path: Path) -> None:
    out = tmp_path / "control"
    proc = run_cli("check", str(examples["control"] / "check.yaml"), "--out", str(out), "--json")
    assert proc.returncode == 0, proc.stderr
    base = json.loads((out / "result.json").read_text(encoding="utf-8"))
    mutations = [
        lambda doc: doc["result"].update(status="PASS"),
        lambda doc: doc["result"].update(exit_code=2),
        lambda doc: doc.pop("interval_leaves"),
        lambda doc: doc["samples"][0].update(threshold_state="OK"),
    ]
    for mutate in mutations:
        doc = copy.deepcopy(base)
        mutate(doc)
        _violates(doc, "result-v1")


def test_assembly_v2_manifests_and_outputs(cell: Path, tmp_path: Path) -> None:
    manifests = [
        cell / "check.yaml",
        cell / "revised.yaml",
        cell / "toleranced.yaml",
        ROOT / "benchmarks" / "realworld" / "cylinder_clvis" / "check.yaml",
        ROOT / "benchmarks" / "realworld" / "cylinder_clvis_fixed" / "check.yaml",
    ]
    for path in manifests:
        _validate(yaml.safe_load(path.read_text(encoding="utf-8")), "assembly-v2")

    plain_out = tmp_path / "plain"
    plain_proc = run_cli("assembly", str(cell / "check.yaml"), "--out", str(plain_out), "--json")
    assert plain_proc.returncode == 1, plain_proc.stderr
    plain = json.loads((plain_out / "result.json").read_text(encoding="utf-8"))
    assert json.loads(plain_proc.stdout) == plain
    assert plain["schema_version"] == 2 and plain["command"] == "assembly"
    part_ids = {part["id"] for part in plain["parts"]}
    assert plain["reach_bounds"] == {
        "tight": False,
        "methods": {part_id: "aabb_corner" for part_id in part_ids},
    }
    for part in plain["parts"]:
        assert part["reach_bound_method"] == "aabb_corner"
    for pair in plain["pairs"]:
        assert pair["precision"]["reach_bound_method"] == {
            pair["a"]: "aabb_corner",
            pair["b"]: "aabb_corner",
        }
        assert type(pair["advisory_rss_mm"]) in (int, float)
        assert math.isfinite(pair["advisory_rss_mm"])
        assert pair["advisory_note"] == ADVISORY_NOTE

    tight_out = tmp_path / "tight"
    tight_proc = run_cli(
        "assembly", str(cell / "check.yaml"), "--out", str(tight_out), "--json", "--tight-bounds"
    )
    assert tight_proc.returncode == 1, tight_proc.stderr
    tight = json.loads(tight_proc.stdout)
    assert tight == json.loads((tight_out / "result.json").read_text(encoding="utf-8"))
    assert tight["reach_bounds"] == {
        "tight": True,
        "methods": {part_id: "conservative_hull" for part_id in part_ids},
    }
    for part in tight["parts"]:
        assert part["reach_bound_method"] == "conservative_hull"
    for pair in tight["pairs"]:
        assert pair["precision"]["reach_bound_method"] == {
            pair["a"]: "conservative_hull",
            pair["b"]: "conservative_hull",
        }


def test_assembly_v2_rejects_contract_violations(cell: Path) -> None:
    base = yaml.safe_load((cell / "check.yaml").read_text(encoding="utf-8"))
    mutations = [
        lambda doc: doc.update(schema_version=1),
        lambda doc: doc.update(unexpected=True),
        lambda doc: doc["parts"][0].pop("joint"),
        lambda doc: doc["sampling"].update(max_poses_per_pair=2),
        lambda doc: doc.pop("checks"),
    ]
    for mutate in mutations:
        doc = copy.deepcopy(base)
        mutate(doc)
        _violates(doc, "assembly-v2")


def test_assembly_v2_accepts_optional_materials_and_thermal(cell: Path) -> None:
    doc = yaml.safe_load((cell / "check.yaml").read_text(encoding="utf-8"))
    doc["materials"] = {
        "custom_alloy": {
            "cte_per_k": 12.0e-6,
            "cte_uncertainty_per_k": 0.6e-6,
            "valid_temp_c": [-20.0, 150.0],
        }
    }
    doc["parts"][0]["material"] = "al_6061_t6"
    doc["parts"][0]["thermal_anchor_mm"] = [0.0, 0.0, 0.0]
    doc["parts"][1]["material"] = {
        "cte_per_k": 15.0e-6,
        "cte_uncertainty_per_k": 0.4e-6,
        "valid_temp_c": [-40.0, 200.0],
    }
    doc["thermal"] = {
        "reference_temp_c": 20.0,
        "temperatures_c": [20.0, 95.0, 170.0],
        "temperature_uncertainty_c": 2.0,
        "couple_joint_mounts": True,
        "allow_extrapolated_cte": False,
    }
    _validate(doc, "assembly-v2")
    # A thermal block with only temperatures_c relies on documented defaults.
    minimal = copy.deepcopy(doc)
    minimal["thermal"] = {"temperatures_c": [20.0]}
    _validate(minimal, "assembly-v2")
    # Custom catalogue names may be referenced as part material strings.
    named = copy.deepcopy(doc)
    named["parts"][1]["material"] = "custom_alloy"
    _validate(named, "assembly-v2")


def test_assembly_v2_rejects_invalid_material_and_thermal_contracts(cell: Path) -> None:
    base = yaml.safe_load((cell / "check.yaml").read_text(encoding="utf-8"))
    base["parts"][0]["material"] = "al_6061_t6"
    base["parts"][1]["material"] = {"cte_per_k": 1e-5, "cte_uncertainty_per_k": 1e-6}
    base["thermal"] = {
        "reference_temp_c": 20.0,
        "temperatures_c": [20.0, 170.0],
        "temperature_uncertainty_c": 2.0,
    }
    mutations = [
        lambda doc: doc["thermal"].update(temperatures_c=[]),
        lambda doc: doc["thermal"].update(temperature_uncertainty_c=-1.0),
        lambda doc: doc["parts"][0].update(thermal_anchor_mm=[0.0, 0.0]),
        lambda doc: doc["thermal"].pop("temperatures_c"),
        lambda doc: doc["thermal"].update(unexpected=True),
        lambda doc: doc["parts"][1]["material"].update(cte_per_k=0.001),
        lambda doc: doc["parts"][1]["material"].update(cte_uncertainty_per_k=-1e-6),
        lambda doc: doc["parts"][1]["material"].update(unexpected=True),
        lambda doc: doc["parts"][0].update(material=5),
        lambda doc: doc.update(materials={"custom_alloy": {"cte_per_k": 1e-6}}),
    ]
    for mutate in mutations:
        doc = copy.deepcopy(base)
        mutate(doc)
        _violates(doc, "assembly-v2")


def test_import_manifest_and_tight_bounds_output_contract(tmp_path: Path) -> None:
    from OCP.BRep import BRep_Builder
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt
    from OCP.STEPCAFControl import STEPCAFControl_Writer
    from OCP.STEPControl import STEPControl_AsIs
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDocStd import TDocStd_Document
    from OCP.TopoDS import TopoDS_Compound
    from OCP.XCAFDoc import XCAFDoc_DocumentTool

    source = tmp_path / "imported.step"
    document = TDocStd_Document(TCollection_ExtendedString("binXCAF"))
    tool = XCAFDoc_DocumentTool.ShapeTool_s(document.Main())
    builder = BRep_Builder()
    compound = TopoDS_Compound()
    builder.MakeCompound(compound)
    for index in range(2):
        builder.Add(compound, BRepPrimAPI_MakeBox(gp_Pnt(index * 5.0, 0, 0), 1, 1, 1).Shape())
    tool.AddShape(compound, True, True)
    writer = STEPCAFControl_Writer()
    writer.SetNameMode(True)
    assert writer.Transfer(document, STEPControl_AsIs)
    assert writer.Write(str(source))
    imported = tmp_path / "imported"
    report = import_assembly(source, imported, name="ImportedContract")
    assert report["status"] == "OK"
    manifest = yaml.safe_load((imported / "check.yaml").read_text(encoding="utf-8"))
    _validate(manifest, "assembly-v2")
    manifest_ids = {part["id"] for part in manifest["parts"]}
    out = tmp_path / "report"
    proc = run_cli("assembly", str(imported / "check.yaml"), "--out", str(out), "--json", "--tight-bounds")
    assert proc.returncode == 0, proc.stderr
    doc = json.loads(proc.stdout)
    assert doc["status"] == "SCREENED_UNDER_ASSUMPTIONS"
    assert doc["reach_bounds"] == {
        "tight": True,
        "methods": {part_id: "conservative_hull" for part_id in manifest_ids},
    }


def test_comparison_v2_cylinder_clevis_contract(
    comparison_review: tuple[Path, dict[str, Any]],
) -> None:
    out, comparison = comparison_review
    _validate(comparison, "assembly-comparison-v2")
    assert comparison["schema_version"] == 2
    assert comparison["command"] == "assembly-compare"
    assert comparison["exit_code"] == 0
    assert comparison["pairs"]
    for side in ("baseline", "candidate"):
        evidence = json.loads((out / side / "result.json").read_text(encoding="utf-8"))
        assert evidence["schema_version"] == 2 and evidence["command"] == "assembly"
        part_ids = {part["id"] for part in evidence["parts"]}
        assert part_ids == set(evidence["reach_bounds"]["methods"])
        assert evidence["reach_bounds"] == {
            "tight": False,
            "methods": {part_id: "aabb_corner" for part_id in part_ids},
        }
        for pair in evidence["pairs"]:
            assert pair["precision"]["reach_bound_method"] == {
                pair["a"]: "aabb_corner",
                pair["b"]: "aabb_corner",
            }


def test_comparison_v2_rejects_contract_violations(
    comparison_review: tuple[Path, dict[str, Any]],
) -> None:
    comparison = comparison_review[1]
    mutations = [
        lambda doc: doc.update(status="PASS"),
        lambda doc: doc.pop("comparability"),
        lambda doc: doc.update(exit_code=4),
        lambda doc: doc["pairs"][0].pop("matched_poses"),
    ]
    for mutate in mutations:
        doc = copy.deepcopy(comparison)
        mutate(doc)
        _violates(doc, "assembly-comparison-v2")
