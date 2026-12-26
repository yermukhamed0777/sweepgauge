"""Build the synthetic CAD K22 rod-end clevis benchmark with OpenCASCADE.

Two variants are emitted from one solid definition:

``cylinder_clvis`` -- the shipped bracket has its pin hole 0.30 mm off the pin
axis.  With an 8.1 mm pin in an 8.4 mm hole the radial clearance is 0.15 mm, so
the 0.30 mm offset is a 0.15 mm interference that appears only near the end of
the 145 mm stroke.  This is the failure the benchmark is meant to catch.

``cylinder_clvis_fixed`` -- the same parts with the hole centered on the pin
axis.  The radial clearance is 0.15 mm and the assembly passes.

The bracket carries a 12 mm wide relief slot from its left face to the hole at
x=405, so the pin's cylindrical side can lead into the hole without hitting the plate's left
face.  The offset then shows up as 0.15 mm interference in the hole's
cylindrical section, not as a false clash with the plate's front face.

Every STEP is one closed millimetre solid with its zero-pose placement baked
into a common world frame.  The rod/clevis assembly (pin included) is a
prismatic slide along +X by 0..145 mm; the bracket is fixed.  The rod starts 5 mm beyond the body.
The fused pin has 0.05 mm radial interference with the cheeks and leads through the relief
slot into the r=4.2 hole with 0.15 mm radial clearance at the end of the
stroke.  Only the pin/bracket clearance is marginal.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
from OCP.IFSelect import IFSelect_RetDone
from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer

TRAVEL_MM = 145.0
PIN_R = 4.05  # 8.1 mm pin, a 0.05 mm press fit in the clevis
HOLE_R = 4.2
CLEARANCE_R = HOLE_R - PIN_R  # 0.15 mm radial
OFFSET_Y = 0.30  # the shipped error: 0.15 mm radial interference


def _cylinder(radius: float, length: float, center, axis=(0, 0, 1)):
    """Cylinder centred on ``center``, axis ``axis``, length ``length``."""
    d = gp_Dir(*axis)
    start = gp_Pnt(*(c - a * length / 2.0 for c, a in zip(center, axis, strict=True)))
    return BRepPrimAPI_MakeCylinder(gp_Ax2(start, d), radius, length).Shape()


def _box(size, center):
    dx, dy, dz = size
    cx, cy, cz = center
    return BRepPrimAPI_MakeBox(gp_Pnt(cx - dx / 2, cy - dy / 2, cz - dz / 2), dx, dy, dz).Shape()


def _cut(a, b):
    cut = BRepAlgoAPI_Cut(a, b)
    if not cut.IsDone():
        raise RuntimeError("Failed Boolean cut")
    return cut.Shape()


def _fuse(*parts):
    out = parts[0]
    for part in parts[1:]:
        fuse = BRepAlgoAPI_Fuse(out, part)
        if not fuse.IsDone():
            raise RuntimeError("Failed Boolean fuse")
        out = fuse.Shape()
    return out


def _write(shape, name: str, out: Path) -> None:
    path = out / name
    writer = STEPControl_Writer()
    if writer.Transfer(shape, STEPControl_AsIs) != IFSelect_RetDone:
        raise RuntimeError("STEP transfer failed")
    if writer.Write(str(path)) != IFSelect_RetDone:
        raise RuntimeError(f"STEP write failed: {path}")


def _parts(out: Path, hole_y: float) -> None:
    # Fixed body: OD 60, bore 40, axis X, from x=-70 to +70.
    body = _cut(
        _cylinder(30.0, 140.0, (0, 0, 0), (1, 0, 0)),
        _cylinder(20.0, 160.0, (0, 0, 0), (1, 0, 0)),
    )
    _write(body, "CylinderBody.step", out)

    # Rod r=10 from x=75 to 240, butting the clevis fork.
    rod = _cylinder(10.0, 165.0, (157.5, 0, 0), (1, 0, 0))
    # Fork cheeks normal to Z at x=260, 40 wide, 10 thick, 44 wide in Y.
    upper = _box((40, 44, 10), (260, 0, 47))
    lower = _box((40, 44, 10), (260, 0, 13))
    # One through-bore for the 8.1 mm pin, r=4.0 (0.05 press fit), along Z.
    bore = _cylinder(4.0, 120.0, (260, 0, 30), (0, 0, 1))
    upper = _cut(upper, bore)
    lower = _cut(lower, bore)
    # Back web at x=242 joins the cheeks and the rod; it stays below the
    # bracket (z=24..36) so only the pin enters the bracket hole.
    web = _box((4, 44, 9), (242, 0, 17.5))
    # Pin r=4.05 along Z at (260, 0, 30), length 60; it is fused to the clevis
    # so the tool sees one moving solid, exactly as a press-fit pin would be.
    pin = _cylinder(PIN_R, 60.0, (260, 0, 30), (0, 0, 1))
    clevis = _fuse(rod, upper, lower, web, pin)
    _write(clevis, "RodClevis.step", out)

    # Fixed bracket plate x=395..420, z=24..36, y=-50..50.  A 12 mm wide relief
    # slot runs from the left face to the hole at x=405, so the pin's cylindrical side can
    # lead into the hole without hitting the plate's left face; the hole's
    # cylindrical section starts at x=405.  The pin reaches x=405 at the end of
    # the 145 mm stroke and is centred in the r=4.2 hole there.  The slot keeps
    # the disc clear of the plate's left face; the 0.30 mm offset is the 0.15 mm
    # interference in the hole's cylindrical section, and the centered hole has
    # 0.15 mm radial clearance.
    plate = _box((25, 100, 12), (407.5, 0, 30))
    slot = _box((10, 12, 14), (400, 0, 30))
    hole = _cylinder(HOLE_R, 40.0, (405, hole_y, 30), (0, 0, 1))
    bracket = _cut(_cut(plate, slot), hole)
    _write(bracket, "Bracket.step", out)


def _manifest(name: str, hole_y: float, required: float) -> str:
    return f"""schema_version: 2
name: {name}
units: mm
parts:
  - id: CylinderBody
    file: CylinderBody.step
    joint: {{kind: fixed}}
  - id: RodClevis
    parent: CylinderBody
    file: RodClevis.step
    joint: {{kind: prismatic, axis: [1, 0, 0], values_mm: [0, {TRAVEL_MM:g}]}}
  - id: Bracket
    parent: CylinderBody
    file: Bracket.step
    joint: {{kind: fixed}}
# 12 levels: the 0.15 mm clearance must survive the conservative
# AABB bound on the final interval (depth 10 leaves a 0.08 mm lower
# bound, below the 0.10 mm required gap).
sampling: {{max_depth: 12, max_poses_per_pair: 1025}}
checks:
  required_gap_mm: {required:g}
  numerical_allowance_mm: 0.000001
  contact_band_mm: 0.000001
  volume_tolerance_mm3: 0.000000001
"""


def build(out: Path, name: str, hole_y: float, required: float) -> None:
    out.mkdir(parents=True, exist_ok=True)
    _parts(out, hole_y)
    (out / "check.yaml").write_text(_manifest(name, hole_y, required), encoding="utf-8")
    print("wrote", out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    target = parser.parse_args().out
    target.mkdir(parents=True, exist_ok=False)
    build(target / "cylinder_clvis", "RodEndClevis", OFFSET_Y, 0.10)
    build(target / "cylinder_clvis_fixed", "RodEndClevisFixed", 0.0, 0.10)
