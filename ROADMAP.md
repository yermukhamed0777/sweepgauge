# SweepGauge roadmap

Current published release: **0.2.0** (alpha), on [PyPI](https://pypi.org/project/sweepgauge/0.2.0/) and the [v0.2.0 GitHub Release](https://github.com/yermukhamed0777/sweepgauge/releases/tag/v0.2.0). Default CLI behaviour and existing v1/v2 contracts are preserved. A screened result is not a safety certificate.

| Milestone | Status | Scope and exit criteria |
|---|---|---|
| **M0 — Runtime and release hardening** | Complete (2026-12-22) | Spawned `multiprocessing` worker supervisor with per-task deadlines and mandatory reaping; lazy-native XDE `import-assembly`; opt-in tight reach bounds with bound-method metadata and advisory RSS metrics; deterministic packaging and release audit. Exit: full suite, realworld gate, clean wheel/sdist audit and fresh-wheel smoke pass. |
| **M1 — Unified adaptive engine and public contracts** | Complete (2026-12-22) | One pure-Python exact-`Fraction` BFS interval driver shared by v1 and v2 planners; output-preserving refactor; CLI `--tight-bounds` on `check`, `tolerance`, `assembly` and `assembly-compare` (default off); schema contract tests for all four shipped schemas including failure cases; roadmap, docs and release inventory updated. Exit: all fixture snapshots byte-identical, CLI flag tests cover AABB default and planar/curved fallback, schema tests pass, full suite and clean wheel/sdist audit pass. |
| **M2 — Adaptive bounds and stress evidence** | Complete (2026-12-22) | Extend conservative interval and reach-bound evidence without weakening the AABB fallback for curved solids; add worst-case refinement, worker-failure and large-assembly stress benchmarks; record reproducible timing and evaluation-count baselines. Exit: new regression tests and benchmarks pass, no status or exit-code regressions, no new runtime dependency, and clean wheel/sdist audit. [Evidence](docs/studies.md): cam 81 → 67, turret 658 → 26, 0 violations in 1,499 comparisons, 120 deterministic pairs and two [thermal shutter variants](docs/materials-thermo.md). |
| **M3 — Public Release Polish, PyPI Readiness & Git Sync** | Complete (2026-12-22) | Interactive offline thermal reports, native-free material lookup, [CAD and CI integrations](docs/integrations.md), release workflow, package metadata, installation docs and release notes. Import, comparison and study tests cover synthetic and malformed inputs with actionable diagnostics. Verification: four schema contracts, 13/13 version-normalized snapshots, full suite, clean archive audit, metadata checks and isolated wheel smoke. |
| **M4 — Installed examples and release verification** | Complete (2026-12-23) | The installed package generates both shutter models. The K14 evaluator compares nominal and reconstructed contact estimates. Verification covers 172 reviewed files, source, sdist and clone suites, 13 reference results, isolated installations, Chromium and WebKit. See [hosted Windows and Ubuntu checks](https://github.com/yermukhamed0777/sweepgauge/actions/workflows/ci.yml) for each commit on `main`. |
| **Public release and validation** | 0.2.0 published (2026-12-23); physical validation pending | The 0.2.0 alpha is published. Follow the [release procedure](docs/release-readiness.md) for later tags. Collect traceable [benchtop readings](benchmarks/k14/README.md), run consented FreeCAD and build123d pilots and record unresolved issues separately. Thermal coupon or hot-stage measurements remain pending. |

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
