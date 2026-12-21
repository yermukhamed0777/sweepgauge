# Changelog

## Unreleased

- Compare v2 assemblies at matched poses and check screened interval reserves.
- Include the generated clevis benchmark in source archives and test it from the installed wheel.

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
