# Changelog

## Unreleased

- Describe the published 0.2.0 alpha in the public docs. Physical K14 readings and thermal measurements remain pending.
- Record handbook or datasheet provenance for catalogue CTE presets. Catalogue uncertainties and windows stay unsourced modelling choices. The Invar 36 coefficient 1.2 µm/m/K remains unsourced.
- Relabel the generated clevis fixture as synthetic CAD.

## [0.2.0] - 2026-12-23

### Thermal reports and integrations

- Ship `sweepgauge example shutter` in the installed package. Generate four STEP solids and two thermal studies in a new folder without a source checkout.
- Exercise freshly installed wheels and source archives outside the repository. Check offline reports, the measurement form and interactive viewers in Chromium and WebKit on Ubuntu CI.
- Add [K14 evaluation](benchmarks/k14/README.md) with nominal and reconstructed contact predictions, residuals, repeatability and propagated uncertainty. Physical readings remain pending.
- Add a self-contained `thermal.html` dashboard with selectable SVG points, per-temperature verdicts and allowances, material windows, warnings and signed radial interference for eligible parallel cylinders. Solid-distance and classification semantics stay unchanged.
- Add `materials list` with category filtering and `materials show` with engineering notes. Both support `--json` without loading the native CAD kernel.
- Add a reusable [GitHub Action](action.yml), an offline [CAD and CI guide](docs/integrations.md) and audited release automation for manual TestPyPI and tagged PyPI Trusted Publishing. The 0.2.0 alpha was published to PyPI and as the v0.2.0 GitHub Release on 2026-12-23.
- Reject incomplete XDE occurrences and stray construction points. Improve diagnostics for invalid comparison reserves and simulation budgets. Verify the installed wheel and preserve all 13 default JSON outputs after normalizing the package version.

### Motion bounds and material screening

- Add opt-in curved reach enclosures with independent analytic checks, per-face box fallback and whole-solid fallback on incomplete coverage. Exercise chained motion, shared ancestors and the diameter cap for wide rotations.
- Add `min_clearance_mm` as a nonnegative alternative to `required_gap_mm`. Trusted zero gap fails even at a zero minimum.
- Add `thermal` and `analyze_thermal_assembly`, eight material presets, custom CTEs, explicit extrapolation warnings, anchor scaling, coupled pivots and additive thermal allowances. Include the two synthetic shutter variants and per-temperature evidence.
- Add cam, turret, reversal, budget, worker-crash and 120-pair regressions. Certified curved bounds and lowest-common-ancestor (LCA) cancellation gave zero violations in 1,499 dense oracle checks. Turret evaluations dropped from 658 in the root-frame control to 26.

### Shared engine, import and reliability

- Unify v1 and v2 adaptive planners on one pure-Python exact-`Fraction` breadth-first interval driver with shared seed, evaluation-budget, displacement-bound, inconsistency and mandatory partition checks.
- Expose optional `--tight-bounds` on `check`, `tolerance`, `assembly`, `assembly-compare` and `thermal`. The default remains AABB. Unsupported geometry falls back to enclosing boxes.
- Test all four JSON Schema contracts, including existing fixtures, negative cases and backward-compatible thermal and clearance extensions.
- Add `import-assembly` for XDE/AP242 multi-solid STEP files: validated millimetre import, baked world-frame part exports, deterministic IDs, provenance `import.json` and a self-verified fixed-joint starter `check.yaml`.
- Replace the private `ProcessPoolExecutor._processes` worker kill path with a public `multiprocessing` supervisor using persistent processes, pipes, monotonic deadlines and guaranteed child reaping; deflake timeout/crash tests.
- Add opt-in conservative tight reach bounds for planar/linear solids and advisory-only RSS tolerance metrics for both v1 `tolerance` and v2 pair stacks; worst-case additive screening remains the sole gate.
- Compare v2 assemblies at matched poses and check screened interval reserves.
- Include the generated clevis benchmark in source archives and test it from the installed wheel.
- Add `--jobs` process workers for `assembly` pairs, `simulate` draws and `assembly-compare` revision sweeps with deterministic ordering and fail-closed worker errors.
- Add `--timeout-s` worker wait limits that kill a hung pool and report `WORKER_TIMEOUT`, including when `--jobs 1`; in-process execution remains the default without a timeout.
- Share exact `Fraction` midpoint and leaf-partition checks between v1 and v2 adaptive planners and unify critical-pose ranking and failure predicates without changing output shapes; v2 keeps its historical non-overlap volume tie-break.
- Share surface-patch mesh vertices and centralize native OCCT imports behind the backend API surface.
- Guard assembly heatmap and reserve colours against zero targets and non-finite ratios, and drain native stdio before restoring JSON stdout on POSIX.

## 0.1.0rc7 (source preview)

- Map sampled STEP surface clearances at a pair's critical pose.
- Run seeded Monte Carlo studies with shared per-build rigid errors and explicit unresolved counts.
- Refine one leaf translation continuously along an authorized direction and replay the exported design.

## 0.1.0rc6 (private candidate)

- Propagate material, mount and indexing bounds along assembly branches and distinguish nominal interference from tolerance shortfalls.
- Search permitted combinations of leaf translations, reimport the geometry and recheck every pair.
- Inspect pair and interval clearance heatmaps offline and export interval reserves to CSV.

## 0.1.0rc5 (private candidate)

- Add v2 assembly manifests, parent-relative revolute and prismatic motion, rigid attachments and synchronized waypoints.
- Screen every pair with adaptive relative-motion bounds and independent budgets. Export measured evidence, a pair table and a world-frame STEP pose.
- Add an interactive offline assembly viewer and a five-part transfer cell with a verified correction.

## 0.1.0rc4 (private candidate)

- Screen additive manufacturing, placement and rotary indexing bounds with a second adaptive sweep.
- Search a discrete set of fixed-part translations, check the exported STEP geometry and reproduce the selected screen after reimport.
- Save an offline search summary, machine-readable trials and reusable nominal and expanded-gap designs.

## 0.1.0rc3 (private candidate)

- Compare two revisions at matched critical poses and screen additional clearance reserve in the CLI and Python API.
- Generate GitHub Actions summaries from the installed wheel and verify both regression and unresolved cases.
- Return exit 2 when doctor cannot complete a passing self-test. Show command-specific help and human-readable errors.

## 0.1.0rc2 (unpublished)

- Rename Kinesis Clearance to SweepGauge. Use the sweepgauge distribution, command and Python module. The public base exception is SweepGaugeError. Existing v1 motion configs remain usable.
- Keep original STEP fixture headers for provenance. Use the new viewer and field kit for new runs.
- Provide a standalone package description, pinned CI actions and release integrity checks.

## 0.1.0rc1 (local only)

- Screen STEP input precision and retain interval evidence for uncertain results.
- Exercise FreeCAD exports and the latch revision fixtures across multiple STEP representations.
- Compare two rocker designs in a standalone 3D viewer with pose and measurement exports.
- Add the printed field kit, offline form and synthetic measurement workflow tests. Physical trials remain pending.
- Adopt MIT, include third-party notices and ship the tests and schemas with the source distribution.
- Run CLI tests through the active interpreter on Windows and Linux.

## 0.1.0.dev0 (local prototype, 2026-12-19)

- Strict YAML/JSON configuration parser with path confinement, duplicate/alias/tag rejection and typed numeric rules.
- Immutable public records and documented error hierarchy.
- Pure right-handed kinematics with absolute poses, exact rational sample keys and Rodrigues cross-checks.
- OCCT adapter: unit verification, single-solid validation, AABB enclosure radius, distance/witness and common-volume evidence, pose export.
- Uniform and deterministic adaptive planners with interval screening, witnesses, unresolved reasons and exact leaf partition.
- Status precedence and strict `result.json`, `poses.csv`, `intervals.csv`, standalone `report.html`, and `pose.json` outputs.
- CLI: `--version`, `doctor`, `example`, `validate`, `check`, `pose`; single-document JSON stdout with native output segregated.
- Original synthetic rotor, control, slider and hinge fixtures with independent analytic tests.
- Local CI workflow file, schemas, documentation and pilot proposals.

No license assigned, no publication, no remote CI run, no physical validation.
