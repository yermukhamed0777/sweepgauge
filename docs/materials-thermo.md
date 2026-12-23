# Differential expansion in an assembly

Use `thermal` to check the same synchronized path at a set of uniform temperatures. The ordinary `assembly` command evaluates the authored, unscaled STEP geometry. The thermal command checks all pairs at each requested temperature, including rigid neighbours. Supply the geometry at the reference temperature in millimetres.

## Reproduce the shutter study

Inspect presets with `sweepgauge materials list --category alloy` or `sweepgauge materials show invar_36 --json`. The catalogue runs without loading the CAD kernel. JSON lists return an array in key order; coefficients use 1/K. The text table scales them by one million.

Open `thermal.html` locally. Hover, click or focus a plotted point or a temperature row to inspect that case. The blue curve gives the sampled unsigned gap; the dashed green curve takes the minimum of each sampled pair gap minus that pair's additive budget. The path-wide screened margin also accounts for motion, required clearance and numerical allowance. A negative adjusted value alone cannot establish physical overlap. For overlapping parallel cylindrical solids with full walls and flat normal caps, `critical.signed_radial_gap_mm` is axis spacing minus the two radii at the sampled pose. This auxiliary measurement appears as a red cross. It never changes the verdict. Other shapes have no inferred penetration depth. Temperature lines are visual guides only.

After installing the package, run each command separately in a writable folder:

```sh
sweepgauge example shutter --out shutter
sweepgauge thermal shutter/al6061_seizure.yaml --out hot-al
sweepgauge thermal shutter/ti64_invar_screened.yaml --out hot-ti
```

The aluminium case deliberately exits 1. The titanium case exits 0. See the [measured gaps and reserves](studies.md#in-situ-shutter). To rebuild the four synthetic STEP solids separately, run `python benchmarks/materials/generate.py --out fresh-geometry` and copy the two YAML manifests beside them. STEP export headers can vary. `python -m pytest -q tests/integration/test_materials_thermal.py` verifies the shipped pair of manifests, the signed radial geometry, the unsigned distance, the overlap volume and the CLI.

For the benchmark's tighter bounds add `--tight-bounds` and use fresh output directories. Override the temperatures with `--temperatures-c=-20,20,160`.

```python
from sweepgauge import analyze_thermal_assembly

report = analyze_thermal_assembly(
    "shutter/ti64_invar_screened.yaml", tight_bounds=True
)
for case in report.temperatures:
    print(case["temperature_c"], case["status"], case["worst_case_margin_mm"])
```

`out_dir` is optional in Python. `report.to_dict()` gives the summary; `report.temperatures` contains full cases in increasing temperature order. `report.exit_code` follows the CLI convention. Invalid input raises a `ConfigError` or the applicable input error.

## Assembly v2 inputs

These are optional extensions to the [assembly manifest](assemblies.md). When using a thermal block, assign `material` to every part. A material may be a preset name, a key from the root `materials` mapping, or the same custom mapping inline. Custom names cannot replace a preset. The fragment below shows one part and the root fields; keep the other parts, checks and sampling limits in the complete manifest.

```yaml
materials:
  coupon: {cte_per_k: 1.2e-5, cte_uncertainty_per_k: 5.0e-7, valid_temp_c: [-40, 180]}
parts:
  - id: Blade
    file: blade.step
    parent: Shaft
    joint: {kind: fixed}
    material: coupon
    thermal_anchor_mm: [0, 0, 0]
thermal:
  reference_temp_c: 20
  temperatures_c: [20, 95, 170]
  temperature_uncertainty_c: 2
  couple_joint_mounts: true
  allow_extrapolated_cte: false
```

`temperatures_c` takes 1–64 distinct finite values above absolute zero. `--temperatures-c` replaces the list. Defaults: 20°C reference, zero temperature uncertainty, origin anchor, both switches false. Both uncertainties must be nonnegative. Use linear CTE in **1/K** (accepted range −0.00005 to 0.0005). A custom `valid_temp_c` is optional; omitting it leaves the user responsible for the applicable range. Check the reference and requested temperatures against the material window. The CLI refuses extrapolation with exit 2 and explains the material concern. Explicit override records `thermal_warnings` and a disclosure in `assumptions`. Verify the entire uncertainty range separately.

### Screening presets

Values are nominal study inputs. The windows and uncertainty allowances are modelling choices. Verify supplier data, grade, processing, orientation and thermal history before engineering use.

| Key | CTE ± uncertainty (µm/m/K) | Window (°C) |
|---|---:|---:|
| `al_6061_t6` | 23.6 ± 0.5 | −60 to 200 |
| `aisi_304` | 17.2 ± 0.4 | −100 to 400 |
| `aisi_316l` | 16.0 ± 0.4 | −100 to 400 |
| `ti_6al_4v` | 8.6 ± 0.3 | −100 to 350 |
| `invar_36` | 1.2 ± 0.3 | −60 to 180 |
| `alumina_995` | 7.2 ± 0.3 | −100 to 600 |
| `sic_sintered` | 4.0 ± 0.2 | −100 to 800 |
| `peek_unfilled` | 47 ± 3 | −40 to 140 |

Exposure around 175–200°C may over-temper 6061-T6. Invar's low-expansion behaviour changes near the Curie inflection (roughly 180–230°C); PEEK changes sharply near its glass transition around 143°C. An override leaves these physical risks in place.

## Model and reserve

For `ΔT = T − T_ref`, the linear strain is `α ΔT` and `s = 1 + α ΔT`. Reject `s ≤ 0.5` or `s ≥ 1.5`, even with extrapolation allowed. Each case starts from the reference solid. OCCT applies a uniform scale `p + s(x − p)` about that part's anchor `p` before composing joint poses. Volumes scale by `s³`. With coupled mounts a child revolute origin becomes `p_parent + s_parent(o − p_parent)`. Root axes and authored travel stay fixed. Anchors and pivots are expressed in the common zero-pose frame.

The farthest reference AABB corner from `p` sets `L_char`. First-order expansion uncertainty contributes `a_th = L_char (|ΔT| δα + |α| δT)` per part. This linearization omits the product `δα δT`. Where that term matters, include extra allowance or use a fuller model. A coupled pivot contributes at most twice its parent displacement allowance at the pivot, since `||(I−R)δo|| ≤ 2||δo||`. Shared rigid motion cancels. The additive pair budget combines these terms with material, mount and index tolerances. RSS is advisory only.

`min_gap_mm` is the smallest trusted sampled unsigned gap. Each screened pair's `worst_case_margin_mm` is the minimum over leaves of midpoint gap minus displacement bound, numerical allowance, required clearance and additive budget. A witnessed shortfall reports the sampled deficit. An unproven positive reserve is null. `sampled_margin_mm` is available separately. The critical pose is a sample; the limiting interval can be elsewhere. The temperature row gives the largest pair thermal allowance and smallest pair reserve; these may belong to different pairs. Inspect the individual `terms` in `per_temp/T_<tag>/result.json`.

`thermal.json` (schema version 1), `thermal.csv` and `thermal.md` summarize each case. For example, −20°C uses `per_temp/T_m20/result.json`. Exit 0 requires every pair screened at every requested temperature. Exit 1 records a failure, overlap, zero gap or reserve shortfall; exit 2 covers configuration, domain, STEP and output errors; exit 3 records incomplete screening without a failure. Only discrete temperatures are checked. The model assumes isothermal free expansion and excludes gradients, transients, restraint stresses, creep, contact forces and changes in material state. No safety or operating-temperature approval follows from this study.
