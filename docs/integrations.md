# CAD and lab integrations

Use CPython 3.12 in a fresh environment. Install the published 0.2.0 alpha with `python -m pip install sweepgauge==0.2.0`, or from the source root run `python -m pip install .`, then `sweepgauge doctor --json`. For a first local check without an exporter, run `sweepgauge example cell --out cell` and `sweepgauge assembly cell/revised.yaml --out review`. Open `review/report.html`. A screened result is not a safety certificate.

## Try a thermal regression with the installed package

```sh
sweepgauge example shutter --out shutter
sweepgauge thermal shutter/al6061_seizure.yaml --out hot-al
sweepgauge thermal shutter/ti64_invar_screened.yaml --out hot-ti
```

Run the commands individually. Expect exit 1 for the aluminium study and 0 for titanium. In each `thermal.html`, select 170°C and inspect the guard/blade pair. The aluminium interference is 0.0501 mm; titanium has 0.09615 mm nominal clearance. In CI, assert each expected exit and inspect `thermal.json` for the corresponding status.

## FreeCAD: retain the assembly frame

1. Save a copy at the intended zero pose. Select the solid components, omit sketches and construction geometry, and export STEP in millimetres. For a single file choose an assembly-preserving export (AP242 where available). Verify that occurrences retain their placements.
2. Run `sweepgauge import-assembly stage.step --out stage --json`. Check `stage/import.json` for part count, units, names and world boxes. A starter manifest has **fixed** joints. For separate STEP files, export one closed solid per file with world placement baked in, place the files beside the YAML, and follow the [assembly example](assemblies.md).
3. Edit `stage/check.yaml`. Give the moving part its parent and a joint such as `joint: {kind: revolute, axis: [0, 0, 1], origin_mm: [0, 0, 0], values_deg: [-45, 45]}`. Check the axis and clearance against the drawing. All moving joints need the same waypoint count.
4. Run `sweepgauge assembly stage/check.yaml --tight-bounds --out sweep`. Static clash checks cover the positions you inspect. Adaptive interval bounds also check travel between those positions, conditional on the stated assumptions. Review unresolved intervals and the exported critical pose before accepting a revision.

## CadQuery or build123d: test a parameter change

In your CAD environment use **one** exporter, with both solids placed in the same world frame. Keep a reviewed `stage.yaml` beside `blade.step` and `guard.step`, referencing those exact filenames. CAD packages are optional authoring tools. You can export separately and run pytest in the SweepGauge environment to avoid native-library conflicts.

```python
# CadQuery: blade and guard are positioned Workplanes.
from cadquery import exporters
exporters.export(blade, "blade.step")
exporters.export(guard, "guard.step")
```

```python
# build123d: blade and guard are positioned solid Parts, dimensions in mm.
from build123d import export_step
export_step(blade, "blade.step")
export_step(guard, "guard.step")
```

```python
# test_stage.py — run python -m pytest -q after every export
from pathlib import Path
from sweepgauge import analyze_assembly, load_assembly

def test_motion(tmp_path):
    model = load_assembly(Path(__file__).with_name("stage.yaml"))
    evidence = analyze_assembly(model, tight_bounds=True, out=tmp_path / "review")
    assert evidence["exit_code"] == 0, (evidence["status"], evidence["representative"])
```

For a lab temperature sweep, add [materials and anchors](materials-thermo.md) and run `sweepgauge thermal stage.yaml --out hot`. Compare measured dimensions at a recorded reference temperature before making physical claims.

## Hardware pull requests

The `v0.2.0` tag and `sweepgauge==0.2.0` package are published. Place this workflow in the downstream repository. Here `approved/` holds the reviewed baseline with its STEP files. Protect it against unreviewed edits. Keep the same IDs, joints, checks, sampling and tolerances across revisions. Use trusted data on isolated runners. Reports may contain private geometry.

```yaml
name: Stage clearance
on: [pull_request]
permissions:
  contents: read
jobs:
  clearance:
    runs-on: ubuntu-latest
    timeout-minutes: 15
    steps:
      - uses: actions/checkout@v4
        with:
          persist-credentials: false
      - uses: yermukhamed0777/sweepgauge@v0.2.0
        id: revision
        with:
          command: assembly-compare
          baseline: approved/stage.yaml
          manifest: candidate/stage.yaml
          reserve-mm: '0.002'
          out: revision-report
      - uses: yermukhamed0777/sweepgauge@v0.2.0
        if: ${{ !cancelled() }}
        id: hot
        with:
          command: thermal
          manifest: candidate/stage.yaml
          out: thermal-report
```

The [action](../action.yml) defaults to `assembly`, tight bounds, Python 3.12 and a Markdown summary. It exposes `status`, `exit-code` and `report-dir`. All nonzero verdicts fail the step. Use `write-summary: 'false'` for sensitive studies; keep `package-spec` under maintainer control. `package-spec: '.'` installs from the action checkout. The CLI defaults to AABB bounds.

## Diagnostics

- Exit 1: inspect the critical pair and the gap, common volume and additive reserve separately. Exit 3: inspect exhausted budgets and borderline results; avoid approving unproven travel.
- Exit 2: `--json` exposes `error.location` and `error.remediation` for input errors. Remove isolated construction points and re-export incomplete XDE components. `NOT_COMPARABLE` lists differing settings. Supply a finite nonnegative `--reserve-mm`. For simulation check the seed and reduce the draw count or per-pair budget to stay within two million possible queries.
- An extrapolation error requires a suitable material window or explicit documented override. A new directory is required for each thermal run.
