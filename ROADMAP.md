# SweepGauge roadmap

Current local release candidate: **0.2.0** (alpha). Default CLI behaviour and existing v1/v2 contracts are preserved. Public distribution requires human approval.

| Milestone | Status | Scope and exit criteria |
|---|---|---|
| **M0 — Runtime and release hardening** | Complete (2026-12-22) | Spawned `multiprocessing` worker supervisor with per-task deadlines and mandatory reaping; lazy-native XDE `import-assembly`; opt-in tight reach bounds with bound-method metadata and advisory RSS metrics; deterministic packaging and release audit. Exit: full suite, realworld gate, clean wheel/sdist audit and fresh-wheel smoke pass. |
| **M1 — Unified adaptive engine and public contracts** | Complete (2026-12-22) | One pure-Python exact-`Fraction` BFS interval driver shared by v1 and v2 planners; output-preserving refactor; CLI `--tight-bounds` on `check`, `tolerance`, `assembly` and `assembly-compare` (default off); schema contract tests for all four shipped schemas including failure cases; roadmap, docs and release inventory updated. Exit: all fixture snapshots byte-identical, CLI flag tests cover AABB default and planar/curved fallback, schema tests pass, full suite and clean wheel/sdist audit pass. |
| **M2 — Adaptive bounds and stress evidence** | Complete (2026-12-22) | Extend conservative interval and reach-bound evidence without weakening the AABB fallback for curved solids; add worst-case refinement, worker-failure and large-assembly stress benchmarks; record reproducible timing and evaluation-count baselines. Exit: new regression tests and benchmarks pass, no status or exit-code regressions, no new runtime dependency, and clean wheel/sdist audit. [Evidence](docs/studies.md): cam 81 → 67, turret 658 → 26, 0 violations in 1,499 comparisons, 120 deterministic pairs and two [thermal shutter variants](docs/materials-thermo.md). |
| **M3 — Public Release Polish, PyPI Readiness & Git Sync** | Complete locally (2026-12-22) | Interactive offline thermal reports, native-free material lookup, [CAD and CI integrations](docs/integrations.md), release workflow, package metadata, installation docs and release notes. Import, comparison and study tests cover synthetic and malformed inputs with actionable diagnostics. Verification: four schema contracts, 13/13 version-normalized snapshots, full suite, clean archive audit, metadata checks and isolated wheel smoke. Sync preparation uses the reviewed predecessor archive. A clean live checkout must still be compared and reconciled before publication. |
| **M0 — Runtime and release hardening** | Complete (2026-12-22) | Worker deadlines and reaping, conservative XDE import, opt-in bounds and repeatable packaging. |
| **M1 — Unified adaptive engine and public contracts** | Complete (2026-12-22) | Shared exact-Fraction interval driver, frozen-result parity and schema contracts. |
| **M2 — Adaptive bounds and stress evidence** | Complete (2026-12-22) | Curved and chained bounds, worker and assembly stress regressions, recorded dense checks. |
| **M3 — Public release polish** | Complete locally (2026-12-22) | Thermal screening, native-free material lookup, CI integration and release metadata. |
| **M4 — Installed examples and release verification** | Complete (2026-12-23) | Verified 172 files, full source/sdist/clone suites and 13 result fixtures. Fresh wheel and sdist smoke checks passed. Local Chromium and WebKit checks passed; hosted Windows and Ubuntu checks passed on [commit `9758768`](https://github.com/yermukhamed0777/sweepgauge/actions/runs/51291565078). The local Git checkout is synchronized on `main`. |
| **Public release and physical validation** | Pending human approval | Configure publishing, review the release package, conduct traceable benchtop measurements and run consented community pilots. Record observations separately from synthetic tests. |
| **Public release and validation** | Pending maintainer approval | Follow the [release procedure](docs/release-readiness.md). Collect traceable [benchtop readings](benchmarks/k14/README.md), run consented FreeCAD and build123d pilots and record unresolved issues separately. |

## Out of scope (human-gated)

These items are not automated by the milestones above and require explicit human action or
approval outside the local software workspace:

- Publishing to PyPI, pushing/merging remotes, tagging, deploying sites or contacting users.
- Physical hardware or benchtop field-kit testing, measurement, safety certification and real
  operating-limit approval.
- Blind user pilots, usability studies and acceptance of operator-facing workflow changes.
- Certifying external CAD exporters using proprietary tools or confidential customer geometry;
  built-in tests use synthetic same-kernel fixtures only.
- Paid compute, external uploads or any real-world safety/regulatory claim.
