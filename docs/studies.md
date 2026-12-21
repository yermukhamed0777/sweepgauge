# From an interference to a proposed change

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

Exit 0 means a completed statistical study, even when failures are recorded. Never use this exit code as a clearance gate. Use `assembly` for the deterministic screen. Keep the seed, original manifest, binary versions and file hashes for repeatability. Use 1 to 10,000 draws, seed 0 through 2^63 minus one, with draws times pair count times maximum poses per pair at most two million. Native query costs vary with geometry.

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
