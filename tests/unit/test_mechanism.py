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


def bounded():
    d = manifest()
    d["tolerances"] = {
        k: dict(material_mm=0.1, mount_mm=0.2, index_deg=60 if k == "Arm" else 0)
        for k in ["Arm", "Tool", "Stop"]
    }
    return d


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("index_deg", 181),
        ("material_mm", -1),
        ("mount_mm", True),
        ("index_deg", "1"),
        ("other", 1),
        ("mount_mm", None),
    ],
)
def test_bad_stack(tmp_path, key, value):
    d = bounded()
    d["tolerances"]["Arm"][key] = value
    with pytest.raises(ConfigError):
        load(tmp_path, d)


def test_all_ids_required(tmp_path):
    d = bounded()
    d["tolerances"]["Tool"]["index_deg"] = 1
    with pytest.raises(ConfigError):
        load(tmp_path, d)
    del d["tolerances"]["Tool"]
    with pytest.raises(ConfigError):
        load(tmp_path, d)
    d["tolerances"]["Missing"] = d["tolerances"]["Arm"]
    with pytest.raises(ConfigError):
        load(tmp_path, d)


def test_shared_rotation_and_mount_cancel_but_material_remains(tmp_path):
    from sweepgauge.assembly import _stack

    d = bounded()
    schema_path = Path(__file__).resolve().parents[2] / "schemas/assembly-v2.json"
    jsonschema.validate(d, json.loads(schema_path.read_bytes()))
    links = {n.part.id: n for n in load(tmp_path, d).links}
    meta = SimpleNamespace(aabb_mm=(1, 2, 0, 4, 6, 0), max_topology_tolerance_mm=0)
    branch = _branches(links, "Tool", "Stop")["Tool"]
    terms = _stack(branch, links["Tool"], meta)
    assert terms[-1]["mm"] == pytest.approx(5 + 4 + 1e-6)
    assert sum(x["mm"] for x in terms) == pytest.approx(9.500001)
    shared = _branches(links, "Arm", "Tool")
    assert sum(x["mm"] for k, b in shared.items() for x in _stack(b, links[k], meta)) == pytest.approx(0.4)


def test_grid_exhaustive_equal_cost_combinations():
    from sweepgauge.resolution import _grid

    grid = _grid(["A", "B"], [(2, 0, 0), (0, -3, 0)], 2, 0.5)
    assert len(grid) == 13 and grid[0] == {}
    assert {"A": (0.5, 0, 0), "B": (0, -0.5, 0)} in grid
    assert sum(len(v) == 2 for v in grid) == 4


@pytest.mark.parametrize(
    ("ray", "steps", "mm"),
    [
        ((0, 0, 0), 1, 1),
        ((math.nan, 1, 1), 1, 1),
        ((1, 1, 1), 128, 1),
        ((1, 1, 1), 1, 0),
        ((1, 1, 1), 1, math.inf),
    ],
)
def test_grid_rejects_invalid_search(ray, steps, mm):
    from sweepgauge.resolution import _grid

    with pytest.raises(ConfigError):
        _grid(["A", "B"], [ray], steps, mm)


def test_seeded_mount_draws_and_shared_frame(tmp_path):
    import random

    from sweepgauge.simulation import _draw

    model = load(tmp_path, bounded())
    a, e = _draw(model, random.Random(21))
    assert (a, e) == _draw(model, random.Random(21))
    assert e != _draw(model, random.Random(42))[1]
    for k, v in e.items():
        assert math.hypot(*v["mount_mm"]) <= 0.2
        assert 0 <= v["material_mm"] <= 0.1
        assert abs(v["index_deg"]) <= (60 if k == "Arm" else 0)
    for t in (0, 0.4, 1, 2):
        poses = a.transforms(t)
        x, y, z = e["Tool"]["mount_mm"]
        d = next(v.coordinate(t) for v in a.links if v.part.id == "Tool")
        assert apply_matrix(poses["Tool"], (0, 0, 0)) == pytest.approx(
            apply_matrix(poses["Arm"], (x + d, y, z))
        )


def test_wilson_reference():
    from sweepgauge.simulation import _wilson

    assert _wilson(0, 10) == pytest.approx((0, 0.2775328))
    assert _wilson(10, 10) == pytest.approx((0.7224672, 1))
    assert _wilson(50, 100) == pytest.approx((0.40383153, 0.59616847))


@pytest.mark.parametrize(("samples", "seed"), [(0, 1), (1, -1), (True, 1), (10001, 1), (1, 2**63)])
def test_invalid_study_limits(tmp_path, samples, seed):
    from sweepgauge import simulate

    with pytest.raises(ConfigError):
        simulate(load(tmp_path, bounded()), samples=samples, seed=seed, out=tmp_path / "sim")


def test_first_observed_window():
    from sweepgauge.resolution import _continuous

    history = []
    for move in _continuous("X", (2, 0, 0), 8, 0.001, history):
        x = move.get("X", (0, 0, 0))[0]
        history.append({"margin_mm": 1 if 1.22 < x < 2.4 or x > 5 else None, "x": x})
    assert 1.22 < min(r["x"] for r in history if r["margin_mm"]) <= 1.221
    assert any(r["x"] == 8 for r in history)
