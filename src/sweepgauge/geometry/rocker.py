"""Synthetic swing arm with bored bosses, a slotted web and a drilled base."""

from pathlib import Path
from typing import Any

from .occt import write_synthetic_step


def make_rocker(out: Path) -> list[Path]:
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

    def box(x: float, y: float, z: float, a: float, b: float, h: float) -> Any:
        return BRepPrimAPI_MakeBox(gp_Pnt(x, y, z), a, b, h).Shape()

    def boss(x: float, y: float, z: float, r: float, h: float) -> Any:
        return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(x, y, z), gp_Dir(0, 0, 1)), r, h).Shape()

    def join(a: Any, b: Any, *, cut: bool = False) -> Any:
        op = (BRepAlgoAPI_Cut if cut else BRepAlgoAPI_Fuse)(a, b)
        op.SimplifyResult()
        return op.Shape()

    arm = join(box(0, -8, 6, 62, 16, 7), boss(0, 0, 5, 15, 11))
    arm = join(arm, boss(62, 0, 5, 11, 10))
    for x, r in [(0, 9), (62, 4)]:
        arm = join(arm, boss(x, 0, 4, r, 14), cut=True)
    slot = join(join(box(21, -3, 4, 23, 6, 12), boss(21, 0, 4, 3, 12)), boss(44, 0, 4, 3, 12))
    arm = join(arm, slot, cut=True)
    base = join(box(-15, -31, -6, 98, 62, 6), box(-22, -24, -6, 112, 48, 6))
    for x in [-15, 83]:
        for y in [-24, 24]:
            base = join(base, boss(x, y, -6, 7, 6))
            base = join(base, boss(x, y, -7, 3, 8), cut=True)
            base = join(base, boss(x, y, -2, 4.7, 3), cut=True)
    base = join(base, boss(0, 0, 0, 5, 18))
    base = join(base, boss(0, 0, 16.5, 5, 2))
    base = join(base, boss(0, 0, 12, 2.5, 8), cut=True)
    files = []
    for file, shape in [
        ("arm.step", arm),
        ("plate.step", join(base, boss(62, 9, 0, 4.5, 17))),
        ("revision.step", join(base, boss(81, 9, 0, 4.5, 17))),
    ]:
        write_synthetic_step(out / file, shape)
        files.append(out / file)
    return files
