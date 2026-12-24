# SweepGauge

[![Windows and Ubuntu CI](https://github.com/yermukhamed0777/sweepgauge/actions/workflows/ci.yml/badge.svg)](https://github.com/yermukhamed0777/sweepgauge/actions/workflows/ci.yml)
[MIT license](LICENSE) · [Contribute](CONTRIBUTING.md) · [Report a problem](https://github.com/yermukhamed0777/sweepgauge/issues/new/choose) · [Security](SECURITY.md)

SweepGauge checks B-Rep STEP assemblies for collisions and loss of clearance along synchronized joint paths. It combines deterministic motion bounds, manufacturing tolerances and differential thermal expansion (CTE) in repeatable CAD and CI checks. Inspect critical poses and temperature cases in offline HTML reports.

## Key capabilities & verified benchmarks

| Capability | Evidence or workflow |
|---|---|
| [Certified curved reach and lowest-common-ancestor bounds](docs/mathematics.md) | Cam: 81 → 67 evaluations. Turret: 658 → 26 against a root-frame control. **0 / 1,499** dense oracle violations. |
| [Differential-CTE screening](docs/studies.md#in-situ-shutter) | In-situ sample stage shutter: Al 6061-T6 has **0.0501 mm interference at 170°C**. Ti-6Al-4V screens at 20, 95 and 170°C with **0.09615 mm** minimum nominal clearance. |
| [Multi-joint assemblies](docs/assemblies.md) | Import a single XDE STEP assembly, author the joints, then check every pair. The 16-part benchmark checks 120 pairs. |
| [Revision gating](docs/assembly-comparison.md) | Compare pull requests at matched poses and require extra clearance reserve. |
| [Offline reports](docs/materials-thermo.md) | Explore 3D playback, select a temperature on the clearance chart and inspect the limiting pair. |

## Quickstart

Use CPython 3.12. Install the published alpha with `python -m pip install sweepgauge==0.2.0`, or from this source tree with `python -m pip install .`. The installed examples run in any writable folder. Choose fresh output directories.

```sh
sweepgauge doctor --json
sweepgauge example control --out control
sweepgauge check control/check.yaml --out gap-review
sweepgauge example cell --out cell
sweepgauge assembly cell/revised.yaml --out cell-review
sweepgauge materials list
sweepgauge example shutter --out stage
sweepgauge thermal stage/ti64_invar_screened.yaml --out thermal-review --tight-bounds
```

Open `cell-review/report.html` and `thermal-review/thermal.html` locally. To gate your own repository with the published 0.2.0 alpha, add this step after checkout:

```yaml
- uses: yermukhamed0777/sweepgauge@v0.2.0
  with:
    command: assembly
    manifest: cad/stage.yaml
```

See [FreeCAD, CadQuery, build123d and GitHub Actions](docs/integrations.md) for export examples, pytest and a two-stage pull request workflow.

## Scope & honesty

This published 0.2.0 alpha screens the authored motion under explicit numerical and geometric assumptions. A screened result is not a safety certificate. The [benchtop protocol](benchmarks/k14/README.md) is ready and awaits recorded hardware readings. Thermal cases assume isothermal free expansion at discrete temperatures. Thermo-elastic stress, bowing, transient heat flow and physical safety require separate analysis. See [limitations](docs/limitations.md).

![Offline rocker comparison showing the original and revised stop](docs/images/rocker.png)

## Start from source

With CPython 3.12 in an activated virtual environment, run the following commands.

```sh
git clone https://github.com/yermukhamed0777/sweepgauge.git
cd sweepgauge
python -m pip install .
python -m sweepgauge doctor --json
```

This experimental project welcomes [contributions](CONTRIBUTING.md), especially minimal STEP examples with known clearances from different CAD exporters. Use synthetic geometry you can share. Include expected values and units. See [surface maps, statistical studies and continuous adjustment](docs/studies.md) for a worked example.

## Screen a hot-stage shutter

The installed package generates the four STEP solids and both manifests. Run these commands individually because the aluminium case intentionally exits 1:

```sh
sweepgauge example shutter --out shutter
sweepgauge thermal shutter/al6061_seizure.yaml --out hot-al
sweepgauge thermal shutter/ti64_invar_screened.yaml --out hot-ti
```

Open `hot-al/thermal.html` and `hot-ti/thermal.html` locally. Both blades start with 0.18 mm clearance. At 170°C the aluminium blade overlaps the guard (exit 1); the titanium blade retains 0.09615 mm nominal clearance and screens at all three temperatures (exit 0). Inspect `thermal.md`, `thermal.csv`, `thermal.json` and the individual `per_temp` results. See [material inputs and assumptions](docs/materials-thermo.md) and [benchmark evidence](docs/studies.md). The study assumes uniform free expansion at discrete temperatures.

`--tight-bounds` is optional for `check`, `tolerance`, `assembly`, `assembly-compare` and `thermal`. It uses exact polyhedral vertices or conservative curved enclosures with a box fallback. Default runs keep the AABB bound. See the [motion and reach derivations](docs/mathematics.md).

## Compare two assembly revisions

From the source root, try the [synthetic CAD clevis benchmark](benchmarks/realworld/README.md).

```sh
python -m sweepgauge assembly-compare benchmarks/realworld/cylinder_clvis/check.yaml benchmarks/realworld/cylinder_clvis_fixed/check.yaml --reserve-mm 0.002 --out review
```

Open `review/report.html` to inspect the matched poses and both 3D reports. Read the [comparison contract](docs/assembly-comparison.md) before using exit codes in CI. An unchanged design can still have interference.

## Review a multi-joint transfer cell

After installation, run these commands from an activated environment in a fresh directory.

```sh
python -m sweepgauge example cell --out cell
python -m sweepgauge assembly cell/check.yaml --out cell-risk
python -m sweepgauge assembly cell/revised.yaml --out cell-revised
python -m sweepgauge resolve cell/toleranced.yaml --part Gate --direction 0 0 1 --steps 5 --step-mm 1 --out resolved
```

The first check deliberately exits 1. Open `cell-risk/report.html` and select Gate / Tool. At the midpoint a rotating arm, extending slide and translating gate bring two parts into 8 cubic millimetres of overlap. Both endpoints are clear. The raised gate revision screens all ten pairs under the stated assumptions. The [assembly guide](docs/assemblies.md) explains joint frames, multiple waypoints and interval bounds. Existing pair commands continue to use v1 files.

The resolver searches permitted home-position changes. Compare the heatmaps in `resolved/before/report.html` and `resolved/solution/evidence/report.html`. A 3 mm lift clears the nominal collision but falls short of the tolerance target. The first screened lift on this grid is 4 mm. Review the [tolerance model and search limits](docs/assemblies.md#assembly-tolerances) before using your own inputs.

## Screen manufacturing variation and relocate a stop

Try this after installing the package. The bounds below are synthetic inputs for the example.

```sh
python -m sweepgauge example slider --out slider
python -m sweepgauge tolerance slider/clear.yaml --moving-mm 0.4 --fixed-mm 0.4 --placement-mm 0.3
python -m sweepgauge optimize slider/clear.yaml --moving-mm 0.4 --fixed-mm 0.4 --placement-mm 0.3 --direction 1 0 0 --step-mm 0.1 --steps 4 --out proposal
python -m sweepgauge check proposal/check.json --out independent-check
```

Expect exit 3 for the tolerance check. The nominal minimum gap is 1 mm. Including the three bounds raises the screening target to 1.15 mm. On this grid SweepGauge selects a 0.2 mm stop shift along +X. Inspect `proposal/search.html` for the budget, all trials and the link to interval evidence. Read [manufacturing assumptions and optimization limits](docs/manufacturing.md) before applying the method to your own geometry.

## Compare a design revision

After installation, run these commands in the activated environment from a fresh directory.

```sh
python -m sweepgauge example hinge --out hinge
python -m sweepgauge compare hinge/check.yaml hinge/revised.yaml --reserve-mm 1
python -m sweepgauge compare hinge/check.yaml hinge/revised.yaml --reserve-mm 2 --json
```

At 90 degrees the original hinge overlaps the stop by 8 cubic millimetres. The revision has a 9 mm gap there. The conservative extra margin across travel is approximately 1.82 mm above the required 0.5 mm. The first comparison exits 0. The second deliberately exits 3. A tighter sampling plan may support more margin. See [revision checks](docs/revisions.md) for semantics, Python usage and CI integration.

## Moving from Kinesis Clearance

Use a new Python 3.12 environment. The command and import are now both `sweepgauge`. Replace `KinesisError` with `SweepGaugeError`. Keep existing v1 YAML files beside their STEP inputs. Regenerate reports in fresh directories to retain the earlier results. The old package name is not an alias.

## Try the published 0.2.0 alpha

SweepGauge 0.2.0 is published on [PyPI](https://pypi.org/project/sweepgauge/0.2.0/) and as the [v0.2.0 GitHub Release](https://github.com/yermukhamed0777/sweepgauge/releases/tag/v0.2.0). It remains alpha software under the [MIT license](LICENSE). From an extracted source directory containing pyproject.toml, installation needs package downloads or a populated cache. Use trusted files and a new output directory for each run.

### Windows PowerShell

If the console launcher is unavailable, use `.\.venv\Scripts\python.exe -m sweepgauge` in place of `& $exe`.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install .
$exe = ".\.venv\Scripts\sweepgauge.exe"
& $exe doctor --json
& $exe example rotor --out examples-local/rotor
& $exe check examples-local/rotor/check.yaml --out reports/rotor --json
$LASTEXITCODE
& $exe example hinge --out examples-local/hinge
& $exe check examples-local/hinge/revised.yaml --out reports/hinge-revised
```

### Linux shell

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install .
sweepgauge doctor --json
sweepgauge example rotor --out examples-local/rotor
sweepgauge check examples-local/rotor/check.yaml --out reports/rotor --json
echo $?
sweepgauge example hinge --out examples-local/hinge
sweepgauge check examples-local/hinge/revised.yaml --out reports/hinge-revised
```

Expect **exit 1** for the rotor. Open `reports/rotor/report.html` to see the collision. The revised hinge should exit 0. Check the doctor's self-test before trusting a run. A successful screen assumes rigid geometry, correct placements and a suitable numerical allowance. It cannot establish physical fit or safety.

If you have the local wheel, replace the dot in the install command with the path to `sweepgauge-0.2.0-py3-none-any.whl`. The native dependency still needs a compatible platform wheel. See [third-party components](THIRD_PARTY.md).

## Interactive 3D review

In PowerShell use the executable from the quick start. In an activated Linux shell replace `& $exe` with `sweepgauge`.

```powershell
& $exe example rocker --out rocker
& $exe view rocker/check.yaml --compare rocker/revised.yaml --frames 65 --out motion.html
```

Open motion.html locally with JavaScript enabled. No server or internet connection is needed. Drag to orbit, Shift-drag to pan, and scroll or pinch to zoom. Choose Path to trace a vertex, move the slider or select a graph point to inspect a measured pose. The red overlay shows intersecting volume through the parts. Gold markers indicate a nearest pair when available. Use Export to save a portable review, a pose PNG or full-precision measurement JSON. The HTML contains part geometry and input fingerprints. Treat it as sensitive if your CAD is private.

The view command measures 3–361 equally spaced poses including both endpoints. It uses the joint and clearance policy from the config and replaces the sweep sampling settings with a display grid. Comparison requires identical motion and check settings. The renderer uses display triangles, while the reported measurements come from the solid kernel. A successful export returns 0 even when interference exists. Use the separate check command for engineering status and interval evidence. No clearance is inferred between frames. Choose a fresh output filename for each export.

Use two single-solid millimetre STEP files with declared length uncertainty. The numerical allowance must cover the sum of the larger of topology tolerance and declared uncertainty for each part. This compatibility rule cannot certify physical fit. See [verification notes](docs/validation.md).

## What the rotor example actually found

The rotor uses two spherical tips of radius 0.1 mm. The moving center is at (100, 0, 0); the fixed center is at 100 mm radius and 0.37°, rotating around +Z from 0° to 1°. Required gap is 0.05 mm.

With the adaptive default (`max_depth: 8`, `max_evaluations: 4097`) this implementation produced:

| Quantity | Value |
|---|---|
| Result | `FAIL`, exit code 1 |
| Distinct evaluations | 41 |
| First sampled threshold violation | 0.228515625° (gap ≈ 0.04694 mm) |
| First positive-volume witness | 0.375° (common volume ≈ 0.003914857 mm³) |
| Analytic overlap window | 0.25540842° … 0.48459158° |
| Enclosing radius used for bounds | ≈ 100.10005 mm |

The first sampled failure is **not** the physical contact onset. The report keeps both failure coordinates separately and does not interpolate between poses.

The revised hinge is the clear counterpart. A 40 × 2 mm arm pivots about (10, 2, 0) through 180°. With the original stop at y = 31…33 mm the arm covers it at 90° with 8 mm³ common volume and the check FAILs. With the stop shifted to y = 51…53 mm, beyond the pivot's maximum reach of 2 + √(40² + 1²) ≈ 42.012 mm, the same settings produce `SCREENED_UNDER_ASSUMPTIONS` (exit 0) with a smallest sampled gap of 9.0 mm. Open `reports/rotor/report.html` and `reports/hinge-revised/report.html` offline to review the evidence.

## Preparing your own two parts

1. Export each part **separately**, with its local placement baked in, in the original assembly world frame. Do not move either part's origin to make a convenient joint frame.
2. Save as `.step` or `.stp`, millimetres, with an explicit unit declaration. Files declaring other or ambiguous units are rejected rather than silently rescaled.
3. Each file must contain exactly one valid closed solid. Export just the rotating arm, not the whole assembly; leftover wires, faces or extra solids produce an actionable error.
4. Write a YAML (or equivalent JSON) config next to the two files. Start from `examples-local/rotor/check.yaml`.
5. Choose `motion.origin_mm` as a point on the axis in world coordinates and `motion.axis` as the axis direction (non-unit vectors are normalized once). For a revolute joint set `start_deg`/`end_deg`; for a slide set `start_mm`/`end_mm` and use `min_span_mm`.

Run `validate <config> --json` first. It checks the schema, path confinement, units, solid count and bounding ranges but does not run a sweep.

## Inspecting units

`validate` and `check` record each file's declared units, system length unit, SHA-256, world AABB, volume and import warnings. A file declaring `metre` or `inch` is rejected: setting `units: mm` in YAML does not change the STEP file. Same-kernel STEP round trips show internal consistency only; they are not independent measurement.

## Reproducing a failure pose in a CAD editor

```powershell
& $exe pose examples-local\rotor\check.yaml --at 0.375 --out reports\pose
```

This exports `moving.step` and `fixed.step` as two parts at that absolute pose, plus `pose.json` with the measurement from the same production code. Place both exports in the same world frame in your CAD editor. The exports represent the sampled pose only. A successful export returns exit 0 even when the geometry overlaps; read the finding in `pose.json`.

## Exit codes for check

| Code | Status | What to do |
|---|---|---|
| 0 | `SCREENED_UNDER_ASSUMPTIONS` | Adaptive-only complete partition screened; record the stated assumptions. |
| 1 | `FAIL` | A reliable overlap or below-threshold witness exists. Block the merge; inspect the witness pose. |
| 2 | `ERROR` | Invalid input, bad import, unavailable backend or output failure. No trustworthy completed analysis. |
| 3 | `UNRESOLVED` / `SAMPLED_ONLY` | Unknown, borderline, errored pose or unresolved interval; or uniform sampling only. Do not treat as a pass. |

Only exit 0 is a clearance pass, and it is conditional on the documented assumptions. Exit 1 and exit 3 both block a "cleared" claim. `validate`, `doctor`, `example` and `pose` use 0 for success and 2 for operational errors.

## Python API

```python
from sweepgauge import analyze, load_config, write_report

config = load_config("examples-local/hinge/revised.yaml")
result = analyze(config)          # returns data; prints nothing, never exits
print(result.status, result.exit_code)
write_report(result, "reports/api")
```

Errors are typed (`ConfigError`, `InputError`, `BackendUnavailableError`, `OutputError`, etc.) and carry a stable code, message, location and remediation. A geometry backend can be injected into `analyze(config, backend=...)` for tests or a future mesh adapter.

## Tabletop experiment

The [printable kit](benchmarks/k14/Print-K14.pdf) and [measurement protocol](benchmarks/k14/README.md) are included with the source. Physical experiments are pending.

## Documentation

- [Mathematics and interval bounds](docs/mathematics.md)
- [Input and output contracts](docs/input-and-output.md)
- [Comparison with existing tools](docs/comparison.md)
- [Limitations](docs/limitations.md)
- [Local validation evidence](docs/validation.md)
- [Pilot exercises](docs/pilot.md)
- [Release readiness](docs/release-readiness.md)
- [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Changelog](CHANGELOG.md)
