import itertools
import json
import math
from pathlib import Path
from types import SimpleNamespace

import jsonschema
import pytest

from sweepgauge import ConfigError, load_assembly
from sweepgauge.assembly import _bound, _branches
from sweepgauge.motion import apply_matrix


def manifest():
    return {
        "schema_version": 2,
        "units": "mm",
        "name": "Rig",
        "parts": [
            {
                "id": "Tool",
                "parent": "Arm",
                "file": "part.step",
                "joint": {"kind": "prismatic", "axis": [2, 0, 0], "values_mm": [0, 4, -2]},
            },
            {
                "id": "Arm",
                "file": "part.step",
                "joint": {
                    "kind": "revolute",
                    "axis": [0, 0, 3],
                    "origin_mm": [1, 2, 0],
                    "values_deg": [0, 90, -90],
                },
            },
            {"id": "Stop", "file": "part.step", "joint": {"kind": "fixed"}},
        ],
        "sampling": {"max_depth": 8, "max_poses_per_pair": 65},
        "checks": {
            "required_gap_mm": 0.1,
            "numerical_allowance_mm": 1e-6,
            "contact_band_mm": 1e-6,
            "volume_tolerance_mm3": 1e-9,
        },
    }


def load(tmp_path, doc):
    (tmp_path / "part.step").write_bytes(b"synthetic parser input")
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(doc))
    return load_assembly(path)


def test_axis_follows_parent_and_reverses(tmp_path):
    model = load(tmp_path, manifest())
    p = (3, 2, 1)
    assert apply_matrix(model.transforms(1)["Tool"], p) == pytest.approx((1, 8, 1))
    assert apply_matrix(model.transforms(1.5)["Tool"], p) == pytest.approx((4, 2, 1))
    assert apply_matrix(model.transforms(2)["Tool"], p) == pytest.approx((1, 2, 1))
    assert apply_matrix(model.transforms(0)["Tool"], p) == pytest.approx(p)
    with pytest.raises(ConfigError):
        model.transforms(-0.1)


def test_nested_displacement_bound_across_multiple_turns(tmp_path):
    doc = manifest()
    doc["parts"][1]["joint"]["values_deg"] = [-15, 900, 0]
    model = load(tmp_path, doc)
    links = {v.part.id: v for v in model.links}
    assert _branches(links, "Arm", "Tool") == {"Arm": [], "Tool": [links["Tool"]]}
    branch = _branches(links, "Tool", "Stop")["Tool"]
    meta = SimpleNamespace(id="Tool", aabb_mm=(1, 2, 0, 3, 4, 2), max_topology_tolerance_mm=0)
    for a, b in [(0, 1), (0, 0.125), (1.25, 1.5)]:
        mid = model.transforms((a + b) / 2)
        bound = _bound(branch, meta, mid, a, b)
        for i in range(51):
            pose = model.transforms(a + (b - a) * i / 50)
            for p in itertools.product([1.0, 3.0], [2.0, 4.0], [0.0, 2.0]):
                actual = math.dist(apply_matrix(mid["Tool"], p), apply_matrix(pose["Tool"], p))
                assert actual <= bound + 1e-10


@pytest.mark.parametrize(
    "mutate",
    [
        lambda d: d.update(units="inch"),
        lambda d: d.update(schema_version=True),
        lambda d: d.update(parts=[]),
        lambda d: d.update(ignored=True),
        lambda d: d["parts"][1].update(parent="Tool"),
        lambda d: d["parts"][0].update(parent="absent"),
        lambda d: d["parts"][0].update(id="arm"),
        lambda d: d["parts"][0].update(file="../secret.step"),
        lambda d: d["parts"][0]["joint"].update(axis=[0, 0, 0]),
        lambda d: d["parts"][0]["joint"].update(values_mm=[1, 2]),
        lambda d: d["parts"][0]["joint"].update(values_mm=[False, 2, 0]),
        lambda d: d["parts"][2]["joint"].update(values_deg=[1, 2, 3]),
        lambda d: d["sampling"].update(max_poses_per_pair=4),
        lambda d: d["sampling"].update(max_depth=17),
        lambda d: d["checks"].update(numerical_allowance_mm=0.2),
    ],
)
def test_reject_invalid_assembly(tmp_path, mutate):
    doc = manifest()
    mutate(doc)
    with pytest.raises(ConfigError):
        load(tmp_path, doc)


def test_assembly_schema():
    schema = json.loads((Path(__file__).resolve().parents[2] / "schemas/assembly-v2.json").read_text())
    jsonschema.Draft202012Validator.check_schema(schema)
    jsonschema.validate(manifest(), schema)
    bad = manifest()
    bad["parts"][1]["joint"]["values_mm"] = [1, 2, 3]
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(bad, schema)
