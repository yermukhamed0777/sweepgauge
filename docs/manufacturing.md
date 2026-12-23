# Manufacturing bounds and fixed-part relocation

## Inputs

Start with a validated SweepGauge v1 pair in a common millimetre world frame. Include only rigid single solids and one translational or rotary joint. This model assumes the original joint, pivot and travel are still valid after relocation. The operator supplies all bounds and determines which translations are permitted.

| Option | Meaning |
|---|---|
| `--moving-mm` | Upper bound on outward displacement of material on the moving part, in mm |
| `--fixed-mm` | Corresponding bound on the fixed part, in mm |
| `--placement-mm` | Upper bound on relative assembly translation magnitude across travel, in mm |
| `--index-deg` | Maximum absolute rotary coordinate error about the configured axis, from 0 through 180 degrees. Defaults to zero. |
| `--tight-bounds` | Optional `check`/`tolerance` flag: use exact polyhedral vertices and conservative curved reach with AABB fallback. Defaults to off. |

Use nonnegative bounds. Enter zero explicitly for any omitted linear effect. Supply one-sided maximum displacements from nominal. A dimension range, diameter tolerance, standard deviation or general drawing callout needs a geometry-specific conversion before use. For simultaneous orthogonal translation bounds X, Y, Z, a conservative magnitude is `sqrt(X² + Y² + Z²)`. Include an effect only once. Do not infer these inputs from STEP precision metadata.

## Calculation and decision

Assume that at every pose, each point of actual material lies within its declared displacement of some nominal material point. If a rotary indexing error has magnitude at most θ, the additional point displacement is bounded by the chord of a circle at the enclosing radius R. The axis is fixed. R comes from the tolerance-expanded bounding box by default. Use `tight_bounds=True` in `analyze`/`tolerance` for [tighter bounds](mathematics.md). `optimize` keeps its existing box-bound search behaviour.

```text
index loss = 2 R sin(π θ / 360)                     [θ in degrees]
B = moving + fixed + placement + index loss         [mm]
target = configured required gap + B                [mm]
margin = minimum screened leaf lower estimate − target
```

The triangle inequality bounds the possible loss of separation by B. A positive screened margin is conditional on those displacement bounds, rigid motion and the kernel assumptions. The planner already subtracts the numerical allowance from each interval estimate. The stack does not subtract it again. The expanded target gets its own sweep so marginal intervals can subdivide further. A zero stack reuses the nominal sweep.

`contributions_mm` also reports `advisory_rss_mm = sqrt(moving² + fixed² + placement² + index²)`. The top-level JSON adds `advisory_rss_mm` and `advisory_rss_margin_mm` (minimum nominal leaf lower estimate minus the gap and RSS target) when nominal screening exists. These are informational summaries of an independent-error assumption. They are never used for `status`, `exit_code` or `BUDGET_SHORTFALL`: a positive RSS margin with a negative worst-case margin still fails to screen.

| Tolerance result | Exit | Interpretation |
|---|---|---|
| SCREENED_UNDER_ASSUMPTIONS | 0 | Both screens completed with strict clearance above the respective targets |
| FAIL | 1 | A nominal threshold violation or overlap was measured |
| ERROR | 2 | Invalid input or operational failure |
| BUDGET_SHORTFALL | 3 | Nominal screen succeeded but the expanded target has a violating sample. The bounds alone cannot establish actual contact. |
| UNRESOLVED or SAMPLED_ONLY | 3 | Evidence is insufficient. Equality, a limited planner budget and uniform-only sampling cannot establish a screen. |

Only a complete screened result receives a margin. Inspect the nominal and expanded summaries separately in `--json`. The limiting interval has motion units, degrees or millimetres. The margin is a conservative estimate under assumptions, not a measured manufacturing capability.

## Search

```sh
python -m sweepgauge example hinge --out hinge
python -m sweepgauge optimize hinge/check.yaml --moving-mm 0.15 --fixed-mm 0.1 --placement-mm 0.25 --index-deg 0.2 --direction 0 1 0 --step-mm 1 --steps 14 --out hinge-study --json
python -m sweepgauge check hinge-study/check.json --out hinge-repeat
python -m sweepgauge compare hinge/check.yaml hinge-study/design.json
python -m sweepgauge view hinge/check.yaml --compare hinge-study/design.json --out hinge-review.html
```

The hinge example uses illustrative bounds. The nominal gap requirement is 0.5 mm. The radius is about 40.01 mm, so the angular contribution is about 0.14 mm and the target is about 1.14 mm. The arm reaches at most Y = 2 + sqrt(40² + 1²) mm. At a 12 mm shift the near stop face is at Y = 43 mm, only 1 mm from the arm at 90 degrees. At 13 mm the near face is at Y = 44 mm, beyond the worst radial reach by about 1.99 mm. The solver selects 13 mm on this grid.

- Repeat `--direction X Y Z` for each permitted ray. Vectors are normalized. Opposite directions are separate. There is no implicit search in other directions or combinations.
- The zero-shift design is tested first. For each positive integer through `--steps`, test all requested directions at that integer times `--step-mm`. The step must exceed the numerical allowance. At most 128 nonzero trials are permitted. Each sweep retains its own evaluation limit. Runtime can grow substantially with a finely sampled mechanism.
- Select the first distance with a complete screen. At equal distance prefer the largest conservative margin, then the earliest direction. There is no monotonic-clearance assumption. An unresolved smaller displacement could still work. No continuous or global optimum is claimed.
- Each trial starts from the original solid. Nonzero shifts are exported to STEP, reimported and checked for bounding-box translation and volume consistency. A fresh final sweep of the saved design must reproduce the expanded screen. These checks use the same CAD kernel.
- `SCREENED_CANDIDATE` exits 0. `NO_SCREENED_CANDIDATE` exits 3 and preserves the search history without exporting a proposed design. Invalid settings and failed geometry checks exit 2. Use a new output directory each time.

## Outputs and Python API

`search.html` and `search.json` record the decision and tested candidates. A successful bundle includes the original moving STEP, selected fixed STEP, `design.json` with the original requirement, `check.json` with the expanded requirement and a full `evidence/report.html`. Apply tolerance analysis to `design.json`. Applying the same stack to `check.json` would count it twice. Use `design.json` for revision comparison and viewer playback. Keep the folder together and treat exported geometry as sensitive.

```python
from pathlib import Path
from sweepgauge import Tolerances, load_config, optimize, tolerance

cfg = load_config("slider/clear.yaml")
bounds = Tolerances(moving_mm=0.4, fixed_mm=0.4, placement_mm=0.3)
print(tolerance(cfg, bounds)["status"])
result = optimize(cfg, bounds, directions=[(1, 0, 0), (0, 1, 0)],
                  step_mm=0.1, steps=4, out=Path("study"))
print(result["status"], result["selected"])
```

## Physical validation still required

For a passive prototype, record the actual part envelopes, datum placements and indexing error with measurement uncertainty. Check that they fit within the chosen bounds. Inspect mounting space, fasteners, neighbouring parts and whether the stop still performs its intended function. Independently measure gaps at the reported limiting interval, endpoints and closest sampled pose. Record unexpected contact or a measured gap inconsistent with the modeled lower estimate and investigate before relying on the result. No statistical yield, GD&T interpretation, axis tilt, load deflection, thermal model, strength analysis or machinery safety evaluation is included.
