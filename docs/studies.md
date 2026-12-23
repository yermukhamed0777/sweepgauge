# From an interference to a proposed change

## In-situ shutter

The synthetic high-temperature sample stage has an Invar 36 base, a fixed alumina guard, a 316L shaft turning from −45° to +45°, and a blade rigidly carried by the shaft. The eccentric disk has centre radius 35 mm and disk radius 30 mm. The guard post has radius 3 mm and centre radius 68.18 mm. Its inner face is the thermal datum at x = 65.18 mm. This choice holds the aperture radius constant as the guard expands outward. Scaling the guard about the shaft would define a different benchmark. These are clearance envelopes; bearings, attachment hardware and loads are omitted.

At `t = 0.5` the centres align, minimizing their distance. The signed radial gap is `65.18 − 65(1 + α_blade(T − 20))` mm. The test independently subtracts the scaled OCCT solids' axial x-extrema. A negative signed value means interference. The solid-distance query itself returns zero in overlap.

| Blade | °C | Formula / OCCT signed (mm) | Unsigned gap (mm) | Reserve or witnessed deficit (mm) | Evaluations | Result |
|---|---:|---:|---:|---:|---:|---|
| 6061-T6 | 20 | 0.180000 / 0.180000 | 0.180000 | 0.00066172 | 182 | screened |
| 6061-T6 | 95 | 0.064950 / 0.064950 | 0.064950 | −0.02138535 | 35 | fail |
| 6061-T6 | 170 | −0.050100 / −0.050100 | 0 | −0.08918554 | 35 | fail |
| Ti-6Al-4V | 20 | 0.180000 / 0.180000 | 0.180000 | 0.00105137 | 178 | screened |
| Ti-6Al-4V | 95 | 0.138075 / 0.138075 | 0.138075 | 0.00446161 | 226 | screened |
| Ti-6Al-4V | 170 | 0.096150 / 0.096150 | 0.096150 | 0.00004341 | 494 | screened |

All six cases use `--tight-bounds`, a 0.08 mm requirement, a 0.00001 mm numerical allowance and ±2°C uncertainty. Aluminium grows 0.2301 mm at 170°C; the measured common volume is 0.06998738 mm³. At 95°C it already fails clearance without overlap. The titanium blade at 170°C has a sampled reserve of 0.01126022 mm after the pair budget; the interval bound leaves only 0.00004341 mm. Refinement depth affects that lower bound. See [commands and assumptions](materials-thermo.md).

## Adaptive stress evidence

Reproduce with `python -m pytest -q --durations=0 tests/integration/test_stress_bounds.py tests/unit/test_chain_bounds.py tests/unit/test_parallel.py`. The figures below are local Windows observations with CPython 3.12.13 and cadquery-ocp-novtk 8.0.1.1.0. Times cover solver calls and depend on machine load; evaluation counts are the regression measure.

| Case | Control → study evaluations | Seconds | Outcome |
|---|---:|---:|---|
| Eccentric cam, +0.55 mm gap, 0.50 mm required | 81 → 67 | 0.561 → 0.506 | both screened |
| Same cam, 0.004 mm interference | 83 → 71 | 0.628 → 0.580 | both fail |
| Turret, six pairs, root-frame AABB → LCA tight | 658 → 26 | 4.40 → 0.184 | control unresolved, study screened |
| 16 parts, 120 pairs, two tight runs | 360 → 360 | 2.105 → 2.266 | identical JSON |

The cam combines a 40 mm cylinder and a 3 mm lug at radius 42 mm. Tight reach drops from 56.568544 to 45.000925 mm. Its narrow overlap near 1.4° produces a 1.125° witness of 0.00001350834 mm³ in both modes. The turret control deliberately disables common-path cancellation in the test. LCA cancellation removes the shared 180° turret swing from the sensor/finger pair (1.8 mm clearance, 2 mm slide). That pair drops from 257 to 5 evaluations; the complete assembly uses 25.31 times fewer evaluations. The ordinary solver already cancels common ancestors.

Independent dense OCCT distance queries checked `d(q) ≥ d(mid) − D − 1e−7 mm`: **0/289 violations** on 257 cam poses and **0/1,210** on 201 turret poses across all six pairs. Shared endpoints count once per incident leaf. These finite tests complement the [derivation](mathematics.md). The 16-part run loaded 16 solids and built one curved profile per run. Both runs stayed below the 30-second test ceiling.

The reversing slide hits a zero-volume surface kiss in three windows and fails even with zero minimum clearance. A five-evaluation, depth-two cam run retains four budget-limited leaves and exits 3. Exact rational partitions are checked. Worker tests force a crash during initialization with 120 queued tasks, check sibling reaping and restart the queue, alongside timeout and task-crash cases.

## Transfer cell

Start with the [assembly model](assemblies.md) and its synthetic material, mount and index bounds. Install from the [repository](../README.md). Run in an empty folder. Only use trusted STEP files. Each output directory must be new.

```sh
python -m sweepgauge example cell --out cell
python -m sweepgauge assembly cell/toleranced.yaml --surface Gate Tool --level 3 --out before
python -m sweepgauge refine cell/toleranced.yaml --part Gate --direction 0 0 1 --max-mm 5 --precision-mm 0.01 --out change
python -m sweepgauge assembly change/solution/design.json --surface Gate Tool --out after
python -m sweepgauge simulate change/solution/design.json --seed 21 --samples 20 --out study
```

The first assembly check deliberately exits 1. Inspect `before/report.html` and `after/report.html` side by side. Inspect `change/search.json` for rejected proposals and `study/simulation.json` for individual draws. Add `--json` for machine-readable stdout. Treat generated files as sensitive if they contain proprietary geometry.

## Surface inspection

Choose two distinct part IDs. The report opens at that pair's critical sample, which may differ from the representative STEP export or between revisions. Use **Surface pose** to jump back. Display either body alone to see obscured patches. Moving away from the sample restores ordinary assembly colors. The path check still evaluates all pairs.

For each body, split each display triangle into four recursively, project the patch centroid onto the nearest point on that body's CAD boundary, transform it to world coordinates and query distance to the other placed solid with OCCT. Interior points have zero clearance. The display uses one color per patch. Red represents zero, yellow the pair's expanded target and blue twice the target or more. Open `surface.csv` for world coordinates, pose, patch index and gap in mm. Surface distance is unsigned and cannot describe penetration depth.

The level is 0 through 5, default 3. If needed the depth is reduced to keep at most 20,000 patches per body. The effective depth is in the result. For larger starting meshes run without the surface option. Sampling can miss a thin interference, projection can select an adjacent face and the color represents just one point. Use the independent solid and interval checks for classification.

## Continuous adjustment along a ray

`refine` minimizes the tested translation distance to a screened design along one authorized direction for one leaf. It uses the same home-frame, STEP reimport, integrity, all-pair testing and final replay as [the discrete resolver](assemblies.md#search-for-design-changes). Both maximum distance and bracket width are millimetres. Specify a positive precision of at least 0.000001 mm, no larger than the maximum travel of up to 1,000,000 mm.

After zero, the search scouts eight evenly spaced points through the limit. It bisects the interval ending at the first observed screened point. A failed or uncertain midpoint becomes the lower endpoint. Only a fully screened result becomes the upper endpoint. The bracket describes resolution of the search under the current analysis budgets. A narrow feasible island can be missed, and different sampling limits may change the answer. A clear baseline returns a zero move. No screened proposal returns exit 3 without a solution. Use `resolve` for simultaneous discrete changes.

On the supplied path the original midpoint overlap is 8 cubic millimetres. In the reference run, 3.193359375 mm of lift remained unresolved while 3.203125 mm screened all ten pairs. The latter saves about 0.797 mm relative to the first successful whole-millimetre move. Verify mount fit and function independently.

## Monte Carlo tolerance study

`simulate` samples one manufactured build at a time. Each link draws a mount vector uniformly by volume inside the allowed ball in its parent frame, an indexing offset uniformly between the negative and positive limit, and an outward material allowance uniformly from zero to its limit. Inputs are independent across links and error types. A given link's values stay fixed across the entire motion and are shared by all affected pairs. Children inherit the actual perturbed parent transform. The two sampled material allowances increase the gap threshold. Material is an envelope approximation and does not reshape the CAD solids.

Each draw checks all pairs with the adaptive solver. A reliable violation takes precedence over unresolved pairs. A draw screens only if all pairs screen. The JSON reports counts by pair and by build, the failure fraction, the fraction including unresolved draws as possible failures, and a two-sided 95% Wilson interval for the observed failure indicator. The interval quantifies sampling variability under these assumptions. It excludes model error. A zero count in 20 draws still has a Wilson upper endpoint around 16%. Calibrate distributions and dependencies before making any claim about production yield.

Exit 0 means a completed statistical study, even when failures are recorded. Never use this exit code as a clearance gate. Use `assembly` for the deterministic screen. Keep the seed, original manifest, binary versions and file hashes for repeatability. Use 1 to 10,000 draws, seed 0 through 2^63 minus one, with draws times pair count times maximum poses per pair at most two million. Native query costs vary with geometry. `--jobs` (1 to 64, default 1) evaluates draws in spawned worker processes when set above 1. `--jobs 1` runs in-process unless `--timeout-s` is supplied, which forces a spawned worker so a hung draw can be killed. The draw sequence and ordered trial output match a sequential run with the same seed. A terminated worker fails the study instead of returning partial counts. `--timeout-s` bounds the parent wait for each worker result; a timeout kills and reaps the workers and fails closed with `WORKER_TIMEOUT`.

## Python

```python
from pathlib import Path
from sweepgauge import analyze_assembly, load_assembly, refine, simulate

model = load_assembly("cell/toleranced.yaml")
mapped = analyze_assembly(model, surface=("Gate", "Tool"), level=2, out=Path("map-api"))
proposal = refine("cell/toleranced.yaml", part="Gate", direction=(0, 0, 1),
                  max_mm=5, precision_mm=0.01, out=Path("move-api"))
if proposal["selected"] is not None:
    revised = load_assembly("move-api/solution/design.json")
    print(simulate(revised, samples=20, seed=21, out=Path("study-api"))["counts"])
```
