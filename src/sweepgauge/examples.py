"""Original deterministic synthetic fixtures and runnable example configurations."""

from __future__ import annotations

from math import cos, radians, sin
from pathlib import Path

from .errors import InputError, SweepGaugeError
from .geometry.occt import write_synthetic_step

EXAMPLE_NAMES = ("rotor", "control", "slider", "hinge", "rocker", "cell", "shutter")

_SHUTTER = """schema_version: 2
name: InSituShutterAl6061
units: mm
parts:
  - {id: StageBase, file: StageBase.step, joint: {kind: fixed}, material: invar_36}
  - id: ApertureGuard
    file: ApertureGuard.step
    parent: StageBase
    joint: {kind: fixed}
    material: alumina_995
    thermal_anchor_mm: [65.18, 0, 0]
  - id: ShutterShaft
    file: ShutterShaft.step
    parent: StageBase
    joint: {kind: revolute, origin_mm: [0, 0, 0], axis: [0, 0, 1], values_deg: [-45, 45]}
    material: aisi_316l
  - id: ShutterBlade
    file: ShutterBlade.step
    parent: ShutterShaft
    joint: {kind: fixed}
    material: al_6061_t6
sampling: {max_depth: 13, max_poses_per_pair: 1025}
checks:
  min_clearance_mm: 0.08
  numerical_allowance_mm: 0.00001
  contact_band_mm: 0.00001
  volume_tolerance_mm3: 1.0e-9
thermal:
  reference_temp_c: 20.0
  temperatures_c: [20.0, 95.0, 170.0]
  temperature_uncertainty_c: 2.0
  couple_joint_mounts: true
"""

_SHUTTER_README = """# In-situ high-temperature sample stage shutter

Run each command from this folder. Use a fresh output directory for each study.

```sh
sweepgauge thermal al6061_seizure.yaml --out hot-al
sweepgauge thermal ti64_invar_screened.yaml --out hot-ti
```

Open each thermal.html. Both blades start with 0.18 mm clearance. At 170 °C the
aluminium blade interferes by 0.0501 mm (exit 1). Titanium retains a nominal
0.09615 mm gap (exit 0). These synthetic envelopes assume free, uniform
expansion at three discrete temperatures. They cannot establish safe operation.
"""


def write_shutter_geometry(folder: Path) -> list[Path]:
    """Write the same four STEP envelopes for the benchmark and installed example."""
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

    base = folder / "StageBase.step"
    write_synthetic_step(base, BRepPrimAPI_MakeBox(gp_Pnt(-10, -45, -14), 85, 90, 4).Shape())
    paths = [base]
    # At alignment the disk reaches x=65 mm. The guard is anchored at its inner tangent.
    for name, x, z, radius, height in (
        ("ApertureGuard", 68.18, -3, 3, 6),
        ("ShutterShaft", 0, -7, 3, 11),
        ("ShutterBlade", 35, -1, 30, 2),
    ):
        path = folder / f"{name}.step"
        axis = gp_Ax2(gp_Pnt(x, 0, z), gp_Dir(0, 0, 1))
        write_synthetic_step(path, BRepPrimAPI_MakeCylinder(axis, radius, height).Shape())
        paths.append(path)
    return paths


_CHECKS = """checks:
  required_gap_mm: 0.05
  numerical_allowance_mm: 0.000001
  contact_band_mm: 0.000001
  volume_tolerance_mm3: 0.000000001
"""

_HINGE_CHECKS = """checks:
  required_gap_mm: 0.5
  numerical_allowance_mm: 0.000001
  contact_band_mm: 0.000001
  volume_tolerance_mm3: 0.000000001
"""

_ADAPT_ROT = """sampling:
  mode: adaptive
  max_depth: 8
  max_evaluations: 4097
  min_span_deg: 0.0001
"""

_ADAPT_LIN = """sampling:
  mode: adaptive
  max_depth: 8
  max_evaluations: 4097
  min_span_mm: 0.0001
"""

_UNIFORM_LIN = """sampling:
  mode: uniform
  intervals: 32
  max_evaluations: 100
"""

_ROTOR_MOTION = """motion:
  kind: revolute
  origin_mm: [0.0, 0.0, 0.0]
  axis: [0.0, 0.0, 1.0]
  start_deg: 0.0
  end_deg: 1.0
"""

_HINGE_MOTION = """motion:
  kind: revolute
  origin_mm: [10.0, 2.0, 0.0]
  axis: [0.0, 0.0, 1.0]
  start_deg: 0.0
  end_deg: 180.0
"""


def _header(name: str) -> str:
    return f"schema_version: 1\nname: {name}\nunits: mm\n"


def _part(id_: str, file: str) -> str:
    return (
        f"moving:\n  id: {id_}\n  file: {file}\n"
        if id_ in ("pin", "cube", "arm")
        else f"fixed:\n  id: {id_}\n  file: {file}\n"
    )


def _rotor_yaml(name: str, obstacle: str) -> str:
    return (
        _header(name)
        + _part("pin", "pin.step")
        + _part("obstacle", obstacle)
        + _ROTOR_MOTION
        + _ADAPT_ROT
        + _CHECKS
    )


def _slider_yaml(name: str, motion: str, sampling: str) -> str:
    return (
        _header(name) + _part("cube", "cube.step") + _part("stop", "stop.step") + motion + sampling + _CHECKS
    )


def _hinge_yaml(name: str, stop: str) -> str:
    return (
        _header(name)
        + _part("arm", "arm.step")
        + _part("stop", stop)
        + _HINGE_MOTION
        + """sampling:
  mode: adaptive
  max_depth: 10
  max_evaluations: 2049
  min_span_deg: 0.0001
"""
        + _HINGE_CHECKS
    )


def generate_example(name: str, out_dir: str | Path) -> list[Path]:
    """Create original STEP files and runnable YAML configs in a new directory."""
    if name not in EXAMPLE_NAMES:
        raise InputError(
            f"unknown example '{name}'",
            remediation="choose one of " + ", ".join(EXAMPLE_NAMES),
        )
    out = Path(out_dir)
    if out.exists() and any(out.iterdir()):
        raise InputError(
            f"output directory is not empty: {out.name}",
            remediation="choose a new output directory",
        )
    out.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []

    try:
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeSphere
        from OCP.gp import gp_Pnt
    except Exception as exc:  # pragma: no cover - depends on optional backend
        raise SweepGaugeError(
            "example generation requires the OCCT backend",
            code="BACKEND_UNAVAILABLE",
            remediation="install cadquery-ocp-novtk==8.0.1.1.0 in the project environment",
        ) from exc

    def box(p: tuple[float, float, float], size: tuple[float, float, float], filename: str) -> None:
        write_synthetic_step(out / filename, BRepPrimAPI_MakeBox(gp_Pnt(*p), *size).Shape())
        written.append(out / filename)

    def sphere(center: tuple[float, float, float], r: float, filename: str) -> None:
        write_synthetic_step(out / filename, BRepPrimAPI_MakeSphere(gp_Pnt(*center), r).Shape())
        written.append(out / filename)

    def yaml(filename: str, content: str) -> None:
        (out / filename).write_text(content, encoding="utf-8")
        written.append(out / filename)

    phi = radians(0.37)
    if name in ("rotor", "control"):
        sphere((100.0, 0.0, 0.0), 0.1, "pin.step")
        radius = 100.0 if name == "rotor" else 101.0
        sphere(
            (radius * cos(phi), radius * sin(phi), 0.0),
            0.1,
            "obstacle.step" if name == "rotor" else "clear.step",
        )
        yaml("check.yaml", _rotor_yaml(name, "obstacle.step" if name == "rotor" else "clear.step"))
    elif name == "shutter":
        written.extend(write_shutter_geometry(out))
        yaml("al6061_seizure.yaml", _SHUTTER)
        titanium = _SHUTTER.replace("Al6061", "Ti64").replace("al_6061_t6", "ti_6al_4v")
        yaml("ti64_invar_screened.yaml", titanium)
        readme = out / "README.md"
        readme.write_text(_SHUTTER_README, encoding="utf-8")
        written.append(readme)
    elif name == "cell":
        box((-3, -3, -4), (6, 6, 2), "base.step")
        box((0, -1, 0), (20, 2, 2), "arm.step")
        box((16, -2, 3), (4, 4, 2), "slide.step")
        box((16, -1, 6), (4, 2, 2), "tool.step")
        box((0, 20, 6), (4, 8, 2), "gate.step")
        box((0, 20, 10), (4, 8, 2), "raised.step")
        cell = (
            """schema_version: 2
name: TransferCell
units: mm
parts:
  - {id: Base, file: base.step, joint: {kind: fixed}}
  - id: Arm
    parent: Base
    file: arm.step
    joint: {kind: revolute, origin_mm: [0,0,0], axis: [0,0,1], values_deg: [0,180]}
  - id: Slide
    parent: Arm
    file: slide.step
    joint: {kind: prismatic, axis: [1,0,0], values_mm: [0,8]}
  - {id: Tool, parent: Slide, file: tool.step, joint: {kind: fixed}}
  - id: Gate
    parent: Base
    file: gate.step
    joint: {kind: prismatic, axis: [1,0,0], values_mm: [6,-6]}
sampling: {max_depth: 10, max_poses_per_pair: 257}
"""
            + _HINGE_CHECKS
        )
        yaml(
            "toleranced.yaml",
            cell
            + """
tolerances:
  Base: {material_mm: 0.03, mount_mm: 0.01, index_deg: 0}
  Arm: {material_mm: 0.03, mount_mm: 0.01, index_deg: 0.05}
  Slide: {material_mm: 0.03, mount_mm: 0.01, index_deg: 0}
  Tool: {material_mm: 0.03, mount_mm: 0.01, index_deg: 0}
  Gate: {material_mm: 0.48, mount_mm: 0.04, index_deg: 0}
""",
        )
        yaml("check.yaml", cell)
        yaml("revised.yaml", cell.replace("gate.step", "raised.step"))
    elif name == "rocker":
        from .geometry.rocker import make_rocker

        written.extend(make_rocker(out))
        for filename, plate, title in [
            ("check.yaml", "plate.step", "Rocker_arm"),
            ("revised.yaml", "revision.step", "Relocated_stop"),
        ]:
            yaml(
                filename,
                _header(title)
                + _part("arm", "arm.step")
                + _part("plate", plate)
                + """motion:
  kind: revolute
  origin_mm: [0, 0, 0]
  axis: [0, 0, 1]
  start_deg: -32
  end_deg: 32
"""
                + _ADAPT_ROT
                + _HINGE_CHECKS.replace("0.5\n", "1.5\n"),
            )
    elif name == "slider":
        box((0.0, 0.0, 0.0), (2.0, 2.0, 2.0), "cube.step")
        box((5.0, 0.0, 0.0), (2.0, 2.0, 2.0), "stop.step")
        yaml("check.yaml", _slider_yaml("slider", _slider_motion(0.0, 8.0), _UNIFORM_LIN))
        yaml("clear.yaml", _slider_yaml("slider_clear", _slider_motion(0.0, 2.0), _ADAPT_LIN))
        yaml("threshold.yaml", _slider_yaml("slider_threshold", _slider_motion(0.0, 2.95), _ADAPT_LIN))
    else:
        box((10.0, 1.0, 0.0), (40.0, 2.0, 2.0), "arm.step")
        box((9.0, 31.0, 0.0), (2.0, 2.0, 2.0), "stop.step")
        box((9.0, 51.0, 0.0), (2.0, 2.0, 2.0), "stop_revised.step")
        yaml("check.yaml", _hinge_yaml("hinge", "stop.step"))
        yaml("revised.yaml", _hinge_yaml("hinge_revised", "stop_revised.step"))
    return written


def _slider_motion(start: float, end: float) -> str:
    return f"motion:\n  kind: prismatic\n  axis: [1.0, 0.0, 0.0]\n  start_mm: {start}\n  end_mm: {end}\n"
