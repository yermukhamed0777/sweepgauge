"""Synthetic same-kernel XDE import tests (no external CAD exporter coverage)."""

from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path

import jsonschema
import pytest
import yaml
from conftest import run_cli

from sweepgauge import import_assembly
from sweepgauge.config import ID_RE
from sweepgauge.errors import InputError, OutputError
from sweepgauge.geometry.occt import available
from sweepgauge.mechanism import load_assembly

pytestmark = pytest.mark.skipif(not available(), reason="OCCT backend unavailable")

CUBE = 4.0
ROOT = Path(__file__).resolve().parents[2]


def validate_manifest(manifest: dict) -> None:
    schema = json.loads((ROOT / "schemas/assembly-v2.json").read_text("utf8"))
    jsonschema.Draft202012Validator.check_schema(schema)
    jsonschema.validate(json.loads(json.dumps(manifest)), schema)


def make_step(
    path: Path,
    *,
    single: bool = False,
    stray: bool = False,
    point: bool = False,
    units: str = "mm",
    names: list[str] | None = None,
    nested: list[str] | None = None,
) -> Path:
    """Author an XDE assembly with nested and repeated product names."""
    from OCP.BRep import BRep_Builder
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.collections import Sequence_TDF_Label
    from OCP.gp import gp_Pnt, gp_Trsf, gp_Vec
    from OCP.STEPCAFControl import STEPCAFControl_Writer
    from OCP.STEPControl import STEPControl_AsIs
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDF import TDF_Label
    from OCP.TDocStd import TDocStd_Document
    from OCP.TopoDS import TopoDS_Compound
    from OCP.XCAFDoc import XCAFDoc_DocumentTool

    document = TDocStd_Document(TCollection_ExtendedString("binXCAF"))
    tool = XCAFDoc_DocumentTool.ShapeTool_s(document.Main())
    builder = BRep_Builder()
    component_names = names or (["Block"] if single else ["Block", "Clear", "Overlap", "Sub"])

    def cube() -> object:
        return BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), CUBE, CUBE, CUBE).Shape()

    def shifted(shape, x: float):
        transform = gp_Trsf()
        transform.SetTranslation(gp_Vec(x, 0, 0))
        return BRepBuilderAPI_Transform(shape, transform, True).Shape()

    def compound(shapes: list[object]):
        result = TopoDS_Compound()
        builder.MakeCompound(result)
        for shape in shapes:
            builder.Add(result, shape)
        return result

    root_shapes = [shifted(cube(), 0.0)]
    if not single:
        root_shapes += [shifted(cube(), 10.0), shifted(cube(), 3.0), compound([shifted(cube(), 20.0)])]
    root = tool.AddShape(compound(root_shapes), True, True)
    TDataStd_Name.Set_s(root, TCollection_ExtendedString("Assembly"))

    def label_tree(label, component_list: list[str], nested: list[str] | None = None) -> None:
        if not tool.IsAssembly_s(label):
            return
        components = Sequence_TDF_Label()
        tool.GetComponents_s(label, components)
        for i in range(1, components.Length() + 1):
            component = components.Value(i)
            TDataStd_Name.Set_s(component, TCollection_ExtendedString(component_list[i - 1]))
            referred = TDF_Label()
            tool.GetReferredShape_s(component, referred)
            TDataStd_Name.Set_s(referred, TCollection_ExtendedString(component_list[i - 1]))
            label_tree(referred, nested or [])

    if single:
        label_tree(root, component_names)
    else:
        label_tree(root, component_names, [component_names[0]] if nested is None else nested)
    if stray:
        tool.AddShape(BRepPrimAPI_MakeBox(1, 1, 1).TopFace(), False, False)
    if point:
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex

        tool.AddShape(BRepBuilderAPI_MakeVertex(gp_Pnt(100, 5, 3)).Shape(), False, False)

    writer = STEPCAFControl_Writer()
    writer.SetNameMode(True)
    assert writer.Transfer(document, STEPControl_AsIs)
    assert writer.Write(str(path))
    if units != "mm":
        text = path.read_text("utf8")
        assert "SI_UNIT(.MILLI.,.METRE.)" in text
        path.write_text(text.replace("SI_UNIT(.MILLI.,.METRE.)", "SI_UNIT(.CENTI.,.METRE.)"), "utf8")
    return path


def test_import_rejects_isolated_construction_point(tmp_path):
    step = make_step(tmp_path / "point.step", point=True)
    out = tmp_path / "result"
    proc = run_cli("import-assembly", str(step), "--out", str(out), "--json")
    assert proc.returncode == 2 and not out.exists()
    assert "vertices" in json.loads(proc.stdout)["error"]["message"]


def test_import_to_comparison_and_study_diagnostics(tmp_path):
    step = make_nested_step(tmp_path / "nested study.step")
    folder = tmp_path / "imported parts"
    assert run_cli("import-assembly", str(step), "--out", str(folder), "--json").returncode == 0
    manifest = folder / "check.yaml"
    revision = folder / "candidate.yaml"
    doc = yaml.safe_load(manifest.read_text(encoding="utf8"))
    doc["sampling"]["max_depth"] = 1
    revision.write_text(yaml.safe_dump(doc), encoding="utf8")
    comparison = run_cli(
        "assembly-compare", str(manifest), str(revision), "--out", str(tmp_path / "cmp"), "--json"
    )
    assert comparison.returncode == 2 and json.loads(comparison.stdout)["status"] == "NOT_COMPARABLE"
    out = tmp_path / "study"
    args = ("simulate", str(manifest), "--seed", "20", "--out", str(out), "--json", "--samples")
    bad = run_cli(*args, "0")
    assert bad.returncode == 2 and not out.exists()
    assert "--samples" in json.loads(bad.stdout)["error"]["remediation"]
    good = run_cli(*args, "1")
    assert good.returncode == 0 and json.loads(good.stdout)["status"] == "SIMULATION_COMPLETE"


def make_nested_step(path: Path) -> Path:
    """Author a two-level assembly with child rotation plus parent translation."""
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec
    from OCP.STEPCAFControl import STEPCAFControl_Writer
    from OCP.STEPControl import STEPControl_AsIs
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDocStd import TDocStd_Document
    from OCP.TopLoc import TopLoc_Location
    from OCP.XCAFDoc import XCAFDoc_DocumentTool

    document = TDocStd_Document(TCollection_ExtendedString("binXCAF"))
    tool = XCAFDoc_DocumentTool.ShapeTool_s(document.Main())

    def name(label, text: str) -> None:
        TDataStd_Name.Set_s(label, TCollection_ExtendedString(text))

    def translation(x: float, y: float, z: float) -> TopLoc_Location:
        trsf = gp_Trsf()
        trsf.SetTranslation(gp_Vec(x, y, z))
        return TopLoc_Location(trsf)

    part = tool.AddShape(BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), CUBE, CUBE, CUBE).Shape(), False, False)
    name(part, "Bracket")
    # Local +90 degree Z rotation maps x,y in [0,4] to x in [-4,0], y in [0,4].
    rotation = gp_Trsf()
    rotation.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)), math.pi / 2)
    sub = tool.NewShape()
    name(sub, "SubAsm")
    inner = tool.AddComponent(sub, part, TopLoc_Location(rotation))
    name(inner, "Inner")
    root = tool.NewShape()
    name(root, "RootAsm")
    sub_instance = tool.AddComponent(root, sub, translation(10.0, 0.0, 10.0))
    name(sub_instance, "SubInst")
    other_instance = tool.AddComponent(root, part, translation(20.0, 5.0, 0.0))
    name(other_instance, "Outer")
    tool.UpdateAssemblies()

    writer = STEPCAFControl_Writer()
    writer.SetNameMode(True)
    assert writer.Transfer(document, STEPControl_AsIs)
    assert writer.Write(str(path))
    return path


def make_many_step(path: Path, count: int) -> Path:
    """Author one flat assembly with ``count`` non-overlapping solid occurrences."""
    from OCP.BRep import BRep_Builder
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt
    from OCP.STEPCAFControl import STEPCAFControl_Writer
    from OCP.STEPControl import STEPControl_AsIs
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDocStd import TDocStd_Document
    from OCP.TopoDS import TopoDS_Compound
    from OCP.XCAFDoc import XCAFDoc_DocumentTool

    document = TDocStd_Document(TCollection_ExtendedString("binXCAF"))
    tool = XCAFDoc_DocumentTool.ShapeTool_s(document.Main())
    builder = BRep_Builder()
    compound = TopoDS_Compound()
    builder.MakeCompound(compound)
    for index in range(count):
        builder.Add(compound, BRepPrimAPI_MakeBox(gp_Pnt(index * 5.0, 0, 0), 1, 1, 1).Shape())
    tool.AddShape(compound, True, True)
    writer = STEPCAFControl_Writer()
    writer.SetNameMode(True)
    assert writer.Transfer(document, STEPControl_AsIs)
    assert writer.Write(str(path))
    return path


def test_xde_import_api_and_cli(tmp_path: Path) -> None:
    source = make_step(tmp_path / "assembly.step")
    out = tmp_path / "imported"
    report = import_assembly(source, out, name="ImportedAssembly")
    assert report["status"] == "OK" and report["name"] == "ImportedAssembly"
    assert report["input"]["sha256"] == hashlib.sha256(source.read_bytes()).hexdigest()
    assert report["input"]["solid_occurrences"] == 4
    assert [p["id"] for p in report["parts"]] == ["Block", "Clear", "Overlap", "Block_2"]
    expected = {
        "Block": (0.0, 4.0),
        "Clear": (10.0, 14.0),
        "Overlap": (3.0, 7.0),
        "Block_2": (20.0, 24.0),
    }
    for part in report["parts"]:
        lo, hi = expected[part["id"]]
        assert part["aabb_mm"][0] == pytest.approx(lo, abs=1e-6)
        assert part["aabb_mm"][3] == pytest.approx(hi, abs=1e-6)
        assert part["volume_mm3"] == pytest.approx(CUBE**3, abs=1e-6)
        assert part["step_uncertainty_mm"] is not None
        assert math.isfinite(part["max_topology_tolerance_mm"])
        assert re.fullmatch(r"\d+(?::\d+)*", part["xde_label"])
        assert "0x" not in part["xde_label"]
    assert json.loads((out / "import.json").read_text("utf8")) == report
    manifest = yaml.safe_load((out / "check.yaml").read_text("utf8"))
    validate_manifest(manifest)
    assert manifest["schema_version"] == 2 and manifest["units"] == "mm"
    assert all(p["joint"] == {"kind": "fixed"} and p["parent"] is None for p in manifest["parts"])
    assert manifest["sampling"] == {"max_depth": 8, "max_poses_per_pair": 257}
    assert load_assembly(out / "check.yaml").name == "ImportedAssembly"

    cli_out = tmp_path / "cli-import"
    proc = run_cli("import-assembly", str(source), "--out", str(cli_out), "--json")
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["status"] == "OK" and len(payload["parts"]) == 4
    assert "Transferring Shape" not in proc.stdout


def test_xde_import_composes_nested_placements(tmp_path: Path) -> None:
    source = make_nested_step(tmp_path / "nested.step")
    first = tmp_path / "first"
    report = import_assembly(source, first, name="Nested Assembly")
    assert report["name"] == "Nested_Assembly"
    assert report["input"]["solid_occurrences"] == 2
    assert [p["id"] for p in report["parts"]] == ["Bracket", "Bracket_2"]
    by_id = {p["id"]: p for p in report["parts"]}
    # Inner child rotated +90 deg about Z, then translated by parent (10, 0, 10).
    assert by_id["Bracket"]["aabb_mm"][0] == pytest.approx(6.0, abs=1e-6)
    assert by_id["Bracket"]["aabb_mm"][3] == pytest.approx(10.0, abs=1e-6)
    assert by_id["Bracket"]["aabb_mm"][2] == pytest.approx(10.0, abs=1e-6)
    assert by_id["Bracket"]["aabb_mm"][5] == pytest.approx(14.0, abs=1e-6)
    # Second occurrence is only translated in the root frame.
    assert by_id["Bracket_2"]["aabb_mm"][0] == pytest.approx(20.0, abs=1e-6)
    assert by_id["Bracket_2"]["aabb_mm"][1] == pytest.approx(5.0, abs=1e-6)
    assert by_id["Bracket_2"]["aabb_mm"][4] == pytest.approx(9.0, abs=1e-6)
    assert [p["xde_path"] for p in report["parts"]] == [
        ["RootAsm", "SubInst", "SubAsm", "Inner", "Bracket"],
        ["RootAsm", "Outer", "Bracket"],
    ]
    assert all(re.fullmatch(r"\d+(?::\d+)*", p["xde_label"]) for p in report["parts"])
    validate_manifest(yaml.safe_load((first / "check.yaml").read_text("utf8")))
    assert load_assembly(first / "check.yaml").name == "Nested_Assembly"

    # Provenance labels and paths must not depend on Python object addresses.
    second = tmp_path / "second"
    again = import_assembly(source, second, name="Nested Assembly")
    assert [p["xde_label"] for p in again["parts"]] == [p["xde_label"] for p in report["parts"]]
    assert [p["xde_path"] for p in again["parts"]] == [p["xde_path"] for p in report["parts"]]


def test_xde_import_sanitizes_ids_with_case_insensitive_dedup(tmp_path: Path) -> None:
    source = make_step(
        tmp_path / "names.step",
        names=["../evil part", "EVIL_PART", "1 block", "!!!"],
        nested=["!!!"],
    )
    out = tmp_path / "named"
    report = import_assembly(source, out)
    ids = [part["id"] for part in report["parts"]]
    assert ids == ["evil_part", "EVIL_PART_2", "P1_block", "Part"]
    assert all(ID_RE.fullmatch(ident) for ident in ids)
    assert len({ident.lower() for ident in ids}) == len(ids)
    assert [part["file"] for part in report["parts"]] == [f"parts/{ident}.step" for ident in ids]
    assert {p.name for p in (out / "parts").iterdir()} == {f"{ident}.step" for ident in ids}
    assert all(".." not in ident and "/" not in ident and "\\" not in ident for ident in ids)


def test_xde_import_rejects_more_than_32_solids(tmp_path: Path) -> None:
    source = make_many_step(tmp_path / "many.step", 33)
    out = tmp_path / "imported"
    with pytest.raises(InputError, match="2 to 32"):
        import_assembly(source, out)
    assert not out.exists()


def test_imported_manifest_runs_assembly(tmp_path: Path) -> None:
    source = make_step(tmp_path / "assembly.step")
    out = tmp_path / "imported"
    import_assembly(source, out)
    proc = run_cli("assembly", str(out / "check.yaml"), "--out", str(tmp_path / "report"), "--json")
    assert proc.returncode == 1, proc.stderr
    doc = json.loads(proc.stdout)
    assert doc["counts"]["FAIL"] == 1
    failing = next(p for p in doc["pairs"] if p["status"] == "FAIL")
    assert {failing["a"], failing["b"]} == {"Block", "Overlap"}
    assert failing["critical"]["volume_mm3"] > 1.0


@pytest.mark.parametrize(
    ("kwargs", "code"),
    [
        ({"single": True}, "INPUT_INVALID"),
        ({"stray": True}, "INPUT_INVALID"),
        ({"units": "centimetre"}, "INPUT_INVALID"),
    ],
)
def test_xde_import_rejects_invalid_sources(tmp_path: Path, kwargs, code) -> None:
    source = make_step(tmp_path / "assembly.step", **kwargs)
    out = tmp_path / "imported"
    proc = run_cli("import-assembly", str(source), "--out", str(out), "--json")
    assert proc.returncode == 2
    assert json.loads(proc.stdout)["error"]["code"] == code
    assert not out.exists()


def test_xde_import_rejects_corrupt_and_existing_output(tmp_path: Path) -> None:
    source = tmp_path / "broken.step"
    source.write_text("ISO-10303-21; HEADER; ENDSEC; END-ISO-10303-21;\n", "utf8")
    proc = run_cli("import-assembly", str(source), "--out", str(tmp_path / "bad"), "--json")
    assert proc.returncode == 2
    assert json.loads(proc.stdout)["error"]["code"] == "INPUT_INVALID"

    binary = tmp_path / "garbage.step"
    binary.write_bytes(b"\x00\x01\x02 not a STEP document")
    with pytest.raises(InputError):
        import_assembly(binary, tmp_path / "bad-binary")
    assert not (tmp_path / "bad-binary").exists()

    valid = make_step(tmp_path / "assembly.step")
    occupied = tmp_path / "occupied"
    occupied.mkdir()
    (occupied / "keep.txt").write_text("keep", "utf8")
    with pytest.raises(OutputError):
        import_assembly(valid, occupied)
    assert (occupied / "keep.txt").read_text("utf8") == "keep"
    original = valid.read_bytes()
    with pytest.raises(OutputError):
        import_assembly(valid, valid)
    assert valid.read_bytes() == original
    with pytest.raises(InputError):
        import_assembly(tmp_path / "missing.step", tmp_path / "never")

    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(InputError):
        import_assembly(binary, empty)
    assert empty.is_dir() and not any(empty.iterdir())
    report = import_assembly(valid, empty)
    assert report["status"] == "OK"
    assert (empty / "check.yaml").is_file() and (empty / "import.json").is_file()
