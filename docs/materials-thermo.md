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

Values remain the shipped nominal study inputs. Numerical CTE, uncertainty and catalogue windows are unchanged. A sourced CTE names a handbook or datasheet that states that same coefficient and a temperature range. Every catalogue uncertainty and every catalogue window is unsourced: those figures stay modelling choices. Verify supplier data, grade, processing, orientation and thermal history before engineering use. `sweepgauge materials show KEY` prints the same provenance.

| Key | CTE (µm/m/K) | Source | Source temperature range | Uncertainty | Catalogue window |
|---|---:|---|---|---|---|
| `al_6061_t6` | 23.6 | [Kaiser Aluminum 6061 sheet, coil and plate](https://online.kaiseraluminum.com/depot/PublicProductInformation/Document/1015/Kaiser_Aluminum_6061_Sheet_Coil_and_Plate.pdf) | 20–100°C | ±0.5 unsourced | −60 to 200 unsourced |
| `aisi_304` | 17.2 | [Columbus Stainless Cr-Ni austenitic datasheet](https://www.cedinox.es/export/sites/cedinox/es/.galleries/DOCUMENTOS-Fichas-tecnicas-Tipos-de-Acero/DOCUMENTOS-Fichas-Acero-Austenitico/Cr-Ni-Austenitics-COLUMBUS-web.pdf) | 0–100°C | ±0.4 unsourced | −100 to 400 unsourced |
| `aisi_316l` | 16.0 | [Industeel UR 316L](https://industeel.arcelormittal.com/wp-content/uploads/2021/03/DS-INOX-UR316Lv2-1.pdf) | 20–100°C | ±0.4 unsourced | −100 to 400 unsourced |
| `ti_6al_4v` | 8.6 | [Maher Ti-6Al-4V Rev 01](https://maher.com/media/pdfs/ti-6al-4v-datasheet-rev-01.pdf) | 20–100°C | ±0.3 unsourced | −100 to 350 unsourced |
| `invar_36` | 1.2 | unsourced | unsourced | ±0.3 unsourced | −60 to 180 unsourced |
| `alumina_995` | 7.2 | [Kyocera AO479S (≥99.5%)](https://www.kyocera-fineceramics.de/fileadmin/user_upload/Download/werkstoffdatenblaetter/aluminiumoxid/Kyocera_Fineceramics_Europe_AO479S.pdf) | 40–400°C | ±0.3 unsourced | −100 to 600 unsourced |
| `sic_sintered` | 4.0 | [Calix CALSIC S](https://www.calixceramics.com/wp-content/uploads/2022/08/Sintered-Silicon-Carbide-Typical-Physical-Properties-1.pdf) | 20–1000°C | ±0.2 unsourced | −100 to 800 unsourced |
| `peek_unfilled` | 47 | [Victrex 450G CMP brochure, ASTM D696](https://www.victrex.com/~/media/4d0832ac86f5418396a835c3ba0537cb.pdf) | below Tg (143°C) | ±3 unsourced | −40 to 140 unsourced |

Columbus Stainless gives 17.2 as a guideline for annealed 304/304L, not a design value. [BSSA's summary of BS EN 10088-1](https://bssa.org.uk/bssa_articles/ambient-temperature-physical-properties-of-stainless-steels-to-bs-en-10088-1/) lists 16.0 × 10⁻⁶/K for 304 over 20–100°C. The catalogue keeps 17.2. Kyocera AO479S is one 99.5% alumina grade; other 99.5% datasheets publish different typical CTE values. The Victrex March 2026 450G datasheet lists ISO 11359-2 CLTE of 45 ppm/K along flow and 55 ppm/K average below 143°C; the catalogue keeps 47 from the older ASTM D696 brochure.

`invar_36` CTE 1.2 µm/m/K has no verified handbook or datasheet that states that figure. [Carpenter Technology Invar 36](https://www.carpentertechnology.com/hubfs/7407324/Material%20Saftey%20Data%20Sheets/Invar%2036.pdf) lists mean CTE 1.30 × 10⁻⁶/°C to 93°C. [Aperam Alloys Imphy Invar strip](https://www.aperam.com/sites/default/files/documents/INVAR.pdf) guarantees linear CTE ≤ 1.5 × 10⁻⁶/°C over 20–100°C. Those nearby manufacturer figures do not source the catalogue value.

Exposure around 175–200°C may over-temper 6061-T6. Invar's low-expansion behaviour changes near the Curie inflection (roughly 180–230°C); PEEK changes sharply near its glass transition around 143°C. An override leaves these physical risks in place. Physical K14 readings and thermal coupon or hot-stage measurements remain pending.

## Model and reserve

For `ΔT = T − T_ref`, the linear strain is `α ΔT` and `s = 1 + α ΔT`. Reject `s ≤ 0.5` or `s ≥ 1.5`, even with extrapolation allowed. Each case starts from the reference solid. OCCT applies a uniform scale `p + s(x − p)` about that part's anchor `p` before composing joint poses. Volumes scale by `s³`. With coupled mounts a child revolute origin becomes `p_parent + s_parent(o − p_parent)`. Root axes and authored travel stay fixed. Anchors and pivots are expressed in the common zero-pose frame.

The farthest reference AABB corner from `p` sets `L_char`. First-order expansion uncertainty contributes `a_th = L_char (|ΔT| δα + |α| δT)` per part. This linearization omits the product `δα δT`. Where that term matters, include extra allowance or use a fuller model. A coupled pivot contributes at most twice its parent displacement allowance at the pivot, since `||(I−R)δo|| ≤ 2||δo||`. Shared rigid motion cancels. The additive pair budget combines these terms with material, mount and index tolerances. RSS is advisory only.

`min_gap_mm` is the smallest trusted sampled unsigned gap. Each screened pair's `worst_case_margin_mm` is the minimum over leaves of midpoint gap minus displacement bound, numerical allowance, required clearance and additive budget. A witnessed shortfall reports the sampled deficit. An unproven positive reserve is null. `sampled_margin_mm` is available separately. The critical pose is a sample; the limiting interval can be elsewhere. The temperature row gives the largest pair thermal allowance and smallest pair reserve; these may belong to different pairs. Inspect the individual `terms` in `per_temp/T_<tag>/result.json`.

`thermal.json` (schema version 1), `thermal.csv` and `thermal.md` summarize each case. For example, −20°C uses `per_temp/T_m20/result.json`. Exit 0 requires every pair screened at every requested temperature. Exit 1 records a failure, overlap, zero gap or reserve shortfall; exit 2 covers configuration, domain, STEP and output errors; exit 3 records incomplete screening without a failure. Only discrete temperatures are checked. The model assumes isothermal free expansion and excludes gradients, transients, restraint stresses, creep, contact forces and changes in material state. No safety or operating-temperature approval follows from this study.
