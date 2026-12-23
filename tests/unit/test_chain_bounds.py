"""Dense oracle sweeps for LCA-relative and chained adaptive reach bounds."""

from __future__ import annotations

import itertools
import json
import math

import pytest

from sweepgauge import load_assembly
from sweepgauge.assembly import _bound, _branches
from sweepgauge.motion import Matrix4, apply_matrix


def _load(tmp_path, parts):
    (tmp_path / "part.step").write_bytes(b"synthetic parser input")
    doc = {
        "schema_version": 2,
        "name": "Chain",
        "units": "mm",
        "parts": parts,
        "sampling": {"max_depth": 8, "max_poses_per_pair": 65},
        "checks": {
            "required_gap_mm": 0.1,
            "numerical_allowance_mm": 1e-6,
            "contact_band_mm": 1e-6,
            "volume_tolerance_mm3": 1e-9,
        },
    }
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(doc), encoding="utf8")
    return load_assembly(path)


def _revolute(origin, axis, values):
    return {
        "kind": "revolute",
        "origin_mm": list(origin),
        "axis": list(axis),
        "values_deg": list(values),
    }


def _prismatic(axis, values):
    return {"kind": "prismatic", "axis": list(axis), "values_mm": list(values)}


def _corners(bounds):
    return list(itertools.product(*zip(bounds[:3], bounds[3:], strict=True)))


class _Meta:
    def __init__(self, ident: str, aabb) -> None:
        self.id = ident
        self.aabb_mm = aabb
        self.max_topology_tolerance_mm = 0.0


def _inverse(m: Matrix4) -> Matrix4:
    # Rigid transforms: R^T and -R^T t.
    r = tuple(tuple(m[j][i] for j in range(3)) for i in range(3))
    t = tuple(-sum(r[i][j] * m[j][3] for j in range(3)) for i in range(3))
    return (
        *tuple((*tuple(r[i]), t[i]) for i in range(3)),
        (0.0, 0.0, 0.0, 1.0),
    )  # type: ignore[return-value]


def _compose(a: Matrix4, b: Matrix4) -> Matrix4:
    return tuple(tuple(sum(a[i][k] * b[k][j] for k in range(4)) for j in range(4)) for i in range(4))  # type: ignore[return-value]


def _lca(model, a: str, b: str) -> str:
    links = {link.part.id: link for link in model.links}

    def chain(k: str) -> list[str]:
        out = []
        while k is not None:
            out.append(k)
            k = links[k].parent  # type: ignore[assignment]
        return out[::-1]

    left, right = chain(a), chain(b)
    common = ""
    for x, y in zip(left, right, strict=False):
        if x != y:
            break
        common = x
    return common


def _relative(poses, lca: str, part: str) -> Matrix4:
    return _compose(_inverse(poses[lca]), poses[part])


def _check_chain_oracle(model, pair, bounds_by_part, *, samples_per_segment=200):
    links = {link.part.id: link for link in model.links}
    branches = _branches(links, *pair)
    metas = {k: _Meta(k, bounds_by_part[k]) for k in branches}
    points = {k: _corners(bounds_by_part[k]) for k in branches}
    lca = _lca(model, *pair)

    interval_seeds = []
    for i in range(model.segments):
        for a, b in ((i, i + 1), (i, i + 0.5), (i + 0.125, i + 0.875)):
            interval_seeds.append((a, b))
    for lo, hi in interval_seeds:
        mid = (lo + hi) / 2.0
        mid_poses = model.transforms(mid)
        bounds = {k: _bound(branches[k], metas[k], mid_poses, lo, hi, tuple(points[k])) for k in branches}
        mid_rel = {k: _relative(mid_poses, lca, k) for k in branches}
        for step in range(samples_per_segment + 1):
            q = lo + (hi - lo) * step / samples_per_segment
            poses = model.transforms(q)
            rel = {k: _relative(poses, lca, k) for k in branches}
            for k in branches:
                # Compare every tip corner at q with its midpoint image in the
                # common LCA frame. The per-branch bounds sum to the pair bound.
                for corner in points[k]:
                    displacement = math.dist(apply_matrix(rel[k], corner), apply_matrix(mid_rel[k], corner))
                    assert displacement <= bounds[k] + 1e-9
            # Direct oracle on relative pair distances at every sample in the LCA frame.
            for pa in points[pair[0]]:
                for pb in points[pair[1]]:
                    d_q = math.dist(apply_matrix(rel[pair[0]], pa), apply_matrix(rel[pair[1]], pb))
                    d_m = math.dist(
                        apply_matrix(mid_rel[pair[0]], pa),
                        apply_matrix(mid_rel[pair[1]], pb),
                    )
                    assert abs(d_q - d_m) <= sum(bounds.values()) + 1e-9


def test_two_dof_serial_chain_dense_oracle(tmp_path):
    model = _load(
        tmp_path,
        [
            {
                "id": "Base",
                "file": "part.step",
                "joint": {"kind": "fixed"},
            },
            {
                "id": "Arm",
                "parent": "Base",
                "file": "part.step",
                "joint": _revolute((10, 20, 0), (0, 0, 1), [0, 140, -35]),
            },
            {
                "id": "Tip",
                "parent": "Arm",
                "file": "part.step",
                "joint": _prismatic((1, 0, 0), [0, 25, 4]),
            },
            {
                "id": "Stop",
                "parent": "Base",
                "file": "part.step",
                "joint": {"kind": "fixed"},
            },
        ],
    )
    bounds = {
        "Arm": (18, -5, -2, 57, 11, 3),
        "Tip": (18, -5, -2, 57, 11, 3),
        "Stop": (80, -5, -2, 90, 5, 2),
    }
    _check_chain_oracle(model, ("Tip", "Stop"), bounds)


def test_three_dof_revolute_chain_dense_oracle(tmp_path):
    model = _load(
        tmp_path,
        [
            {"id": "Base", "file": "part.step", "joint": {"kind": "fixed"}},
            {
                "id": "Shoulder",
                "parent": "Base",
                "file": "part.step",
                "joint": _revolute((0, 0, 0), (0, 0, 1), [-20, 95, 170]),
            },
            {
                "id": "Elbow",
                "parent": "Shoulder",
                "file": "part.step",
                "joint": _revolute((30, 4, 1), (1, 2, 3), [10, -75, 40]),
            },
            {
                "id": "Wrist",
                "parent": "Elbow",
                "file": "part.step",
                "joint": _revolute((52, -7, 6), (0, 1, 0), [0, 185, 5]),
            },
            {
                "id": "Stop",
                "parent": "Base",
                "file": "part.step",
                "joint": {"kind": "fixed"},
            },
        ],
    )
    bounds = {
        "Shoulder": (-28, -12, -3, 44, 21, 9),
        "Elbow": (-28, -12, -3, 44, 21, 9),
        "Wrist": (-28, -12, -3, 44, 21, 9),
        "Stop": (160, -40, -20, 171, -29, -11),
    }
    _check_chain_oracle(model, ("Wrist", "Stop"), bounds, samples_per_segment=120)


def test_lca_cancels_common_moving_ancestor(tmp_path):
    model = _load(
        tmp_path,
        [
            {
                "id": "Stage",
                "file": "part.step",
                "joint": _revolute((0, 0, 0), (0, 0, 1), [0, 180, 0]),
            },
            {
                "id": "Left",
                "parent": "Stage",
                "file": "part.step",
                "joint": _prismatic((1, 0, 0), [0, 8, 0]),
            },
            {
                "id": "Right",
                "parent": "Stage",
                "file": "part.step",
                "joint": {"kind": "fixed"},
            },
        ],
    )
    branches = _branches({link.part.id: link for link in model.links}, "Left", "Right")
    assert branches["Left"] == [next(link for link in model.links if link.part.id == "Left")]
    assert all(node.part.id != "Stage" for branch in branches.values() for node in branch)
    bounds = {"Left": (-4, -3, -1, 6, 5, 2), "Right": (40, -3, -1, 48, 5, 2)}
    _check_chain_oracle(model, ("Left", "Right"), bounds)
    # The pair gap measured in the common Stage frame is independent of the
    # Stage's own full 180 degree rotation, and its variation comes only from
    # the joints below the LCA (the Left slide).
    left_point, right_point = (-4, -3, -1), (48, 5, 2)
    gaps = []
    for q in (0.0, 0.25, 0.5, 1.0, 1.5, 2.0):
        poses = model.transforms(q)
        world_gap = math.dist(
            apply_matrix(poses["Left"], left_point), apply_matrix(poses["Right"], right_point)
        )
        local_gap = math.dist(
            apply_matrix(_relative(poses, "Stage", "Left"), left_point),
            apply_matrix(_relative(poses, "Stage", "Right"), right_point),
        )
        assert world_gap == pytest.approx(local_gap)
        gaps.append(world_gap)
    # Prismatic stroke changes the relative gap monotonically across the paths.
    assert gaps[0] != pytest.approx(gaps[1])
    assert gaps[1] != pytest.approx(gaps[2])


def test_chord_bound_caps_multiple_turns(tmp_path):
    model = _load(
        tmp_path,
        [
            {
                "id": "Rotor",
                "file": "part.step",
                "joint": _revolute((0, 0, 0), (0, 0, 1), [0, 720]),
            },
            {
                "id": "Stop",
                "file": "part.step",
                "joint": {"kind": "fixed"},
            },
        ],
    )
    links = {link.part.id: link for link in model.links}
    meta = _Meta("Rotor", (-5, -2, 0, 5, 2, 0))
    mid: Matrix4 = model.transforms(0.5)
    # Width 720 degrees: any point must be allowed the full diameter 2*R.
    radius = max(math.dist((0, 0, 0), corner) for corner in _corners(meta.aabb_mm))
    bound = _bound([links["Rotor"]], meta, mid, 0, 1)
    assert bound == pytest.approx(2 * (radius + 1e-6))
