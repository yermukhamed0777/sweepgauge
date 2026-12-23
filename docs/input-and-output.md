# Input and output contracts (v1)

## Configuration

UTF-8 YAML or JSON, at most 64 KiB, nesting depth at most 16, one document, no duplicate keys, no aliases or merge keys, no unsafe tags, no non-string keys, no booleans or strings in numeric fields, no NaN/Infinity. Unknown keys are rejected at every level. IDs match `[A-Za-z][A-Za-z0-9_-]{0,63}` and must be distinct ignoring case.

```yaml
schema_version: 1
name: rotor
units: mm
moving: { id: pin, file: pin.step }
fixed: { id: obstacle, file: obstacle.step }
motion:
  kind: revolute
  origin_mm: [0.0, 0.0, 0.0]
  axis: [0.0, 0.0, 1.0]
  start_deg: 0.0
  end_deg: 1.0
sampling:
  mode: adaptive
  max_depth: 8
  max_evaluations: 4097
  min_span_deg: 0.0001
checks:
  required_gap_mm: 0.05
  numerical_allowance_mm: 0.000001
  contact_band_mm: 0.000001
  volume_tolerance_mm3: 0.000000001
```

Prismatic replacement:

```yaml
motion: { kind: prismatic, axis: [1.0, 0.0, 0.0], start_mm: 0.0, end_mm: 8.0 }
sampling: { mode: uniform, intervals: 32, max_evaluations: 100 }
```

Rules enforced at parse time:

- `0 < end − start ≤ 360°` for rotation, positive span for translation; arbitrary negative starts are valid. Absolute coordinate/travel magnitude is bounded to `10⁶`.
- `max_depth` is an integer 0…24; `max_evaluations` is an integer 3…100000; `intervals` is a positive integer and uniform requires `max_evaluations ≥ intervals + 1`. Uniform mode uses exactly `intervals + 1` positions including both endpoints. `min_span_deg`/`min_span_mm` must be positive. Mixed uniform/adaptive keys are rejected.
- Set exactly one of `required_gap_mm` (positive) or `min_clearance_mm` (nonnegative). A trusted zero gap fails either policy, including `min_clearance_mm: 0`.
- `contact_band_mm ≤ numerical_allowance_mm`. For positive clearance the allowance must be smaller than that clearance. Volume tolerance must be positive and finite.
- Relative `.step`/`.stp` files only: absolute, drive-relative, UNC, URL, parent traversal and escaping links are rejected. Aliases to the same file are detected. Each file is non-empty and at most 64 MiB. No filesystem writes occur during validation.

The equivalent JSON form normalizes to the same configuration. The runtime parser and `schemas/config-v1.json` are kept aligned; schema validation is exercised in the regression suite.

## CAD input checks

Each STEP file must contain exactly one valid closed solid in millimetres. The reader checks read status, one transfer root, one transferred shape, solid count, no independent leftover faces/edges/vertices, topology validity, finite positive volume and a finite AABB. Declared units come from the reader's `FileUnits`/`SystemLengthUnit`, never from YAML or comment text. Non-mm, mixed, missing or ambiguous declarations are rejected with a specific remediation. A wrapper around one solid is acceptable; multiple solids, shells, faces, wires and extra free geometry are not. No auto-healing or repositioning.

## Output directory

`check --out` and `pose --out` require a new or empty directory, refuse to overwrite a non-empty destination, and refuse to replace a config or source CAD file. Writes are staged so a failed run cannot leave an apparently complete passing report.

### `result.json`

Strict JSON (`allow_nan=False`), stable key order, no NaN/Infinity, no absolute local paths, hostnames or secrets. Contains schema/tool/kernel versions, input names and SHA-256 fingerprints, normalized configuration, units and transforms, model assumptions, verified import metadata, tolerance settings, result status and exit code, counts, sample extrema, failure references, samples, interval leaves, transition brackets, uncertainty notes and diagnostic codes. Missing values are `null` with a reason. Timing, date and diagnostics are deliberately excluded so the canonical engineering JSON is reproducible on repeated runs of the same bytes and environment.

### `poses.csv`

One row per distinct evaluation, sorted by coordinate, with unit column, pose id, geometry state, threshold state, policy gap, raw distance, common volume, nearest-point coordinates when valid, allowance, trust flags, error code and reason. Text fields that begin with `=`, `+`, `-` or `@` are quoted with a leading apostrophe to prevent spreadsheet formula interpretation; numeric negatives remain numeric.

### `intervals.csv`

One row per leaf: bounds, unit, depth, classification, midpoint id, radius when relevant, movement bound, allowance, lower estimate, witness references and termination reason.

### `report.html`

A standalone local file: no CDN, analytics, external fonts, web server or network dependency. Inline CSS and SVG show measured points, the required-gap line, hatched witness bands and dotted unresolved bands, plus a second interval strip. Status labels are textual and colour-independent. Tables provide a text equivalent of every visual, the assumptions sit next to the result, and a reproducible `pose` command uses only the config file name and a measured coordinate. Narrow screens and printing are supported.

### `pose.json`, `moving.step`, `fixed.step`

Produced by `pose`. The two STEP files are the transformed parts at one absolute pose; `pose.json` carries the finding, unit, coordinate and a reimport reproduction check. A successful export returns 0 even when the finding is an overlap. The exports describe one sampled pose, not a swept range.

## Status precedence

| Exit | Status | Condition |
|---|---|---|
| 2 | ERROR | Invalid input/import, missing backend, fatal run or output failure. |
| 1 | FAIL | Completed analysis with a reliable overlap or below-threshold witness; partial evidence preserved. |
| 3 | UNRESOLVED | No reliable failure but an unknown, borderline, errored pose or unresolved adaptive leaf. |
| 3 | SAMPLED_ONLY | Uniform mode, all samples above, no between-pose coverage. |
| 0 | SCREENED_UNDER_ASSUMPTIONS | Adaptive mode, complete partition screened, no unreliable evidence, all samples above. |

A recoverable pose error is not a fatal import/out failure. A completed FAIL is not downgraded because another region is uncertain.
