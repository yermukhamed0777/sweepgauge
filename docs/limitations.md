# Limitations and assumptions

## Scope

- Version 1 accepts exactly one solid in each of two STEP files, in a common world frame. The `import-assembly` command reads multi-solid XDE/AP242 files and bakes placements into separate single-solid parts; it never infers joints. Joint inference and topology picking remain out of scope.
- Pair studies use one axis. The [assembly command](assemblies.md) supports multiple synchronized axes with one solid per file. No closed-loop constraint solver, exhaustive independent joint-space search, dynamics, torque, deformation, cable routing, statistical or GD&T tolerance analysis, friction, gears, certification or safety judgment.
- No mesh backend, GPU requirement, desktop CAD editor, network at runtime, accounts, telemetry, cloud hosting or AI inference. The core runs on CPU.

## Geometry and kernel

- Results come from one OCCT version (`cadquery-ocp-novtk==8.0.1.1.0`). Same-kernel STEP round trips demonstrate internal consistency, not interoperability with another exporter. Test coverage includes FreeCAD exports and synthetic planar STEP fixtures. Arbitrary exporters remain unverified.
- STEP import requires an explicit millimetre declaration. Files in other units are rejected without conversion; YAML `units:` never overrides file units.
- XDE import accepts only explicit millimetre STEP files with 2 to 32 solid occurrences and no stray free faces, wires or shells. Names are sanitized and deduplicated into identifiers, output is staged atomically, and the starter manifest uses only fixed joints; author real motions manually. Tests build synthetic assemblies with the same OCCT kernel, so no third-party CAD exporter is certified.
- Advisory RSS fields (`advisory_rss_mm`, `advisory_rss_margin_mm`) summarize independent random-error assumptions and are informational only. They never gate screening, change status or alter exit codes; the additive worst-case stack remains the sole decision rule.
- Tiny interference can be hidden by coarse sampling. A uniform pass only certifies the sampled coordinates (`SAMPLED_ONLY`). An adaptive pass screens intervals only using the documented chord bound and operator allowance.
- The unsigned distance from `BRepExtrema` does not give penetration depth. Positive common volume and a positive surface distance at the same pose are retained as contradictory evidence and marked indeterminate.
- Model tolerance, triangulation state and surface quality affect OCCT results. Files with inconsistent or excessive model tolerance should be treated as uncertain; the tool reports what it saw rather than presenting high precision.
- Non-unique minima get a deterministic witness where available. Missing witnesses are reported with a reason; points are never invented for overlap or containment.
- The default enclosing radius uses a tolerance-expanded AABB. `--tight-bounds` on `check`, `tolerance`, `assembly`, `assembly-compare` and `thermal` enables exact polyhedral vertices or [curved enclosures](mathematics.md). Unsupported faces use local boxes. One missing enclosure forces the entire solid back to its AABB. Loose bounds can exhaust the pose budget.
- [Thermal screening](materials-thermo.md) assumes free, isotropic expansion at discrete uniform temperatures. Anchors, effective CTEs and first-order uncertainty bounds are inputs. Verify the material window, ignored uncertainty products and mount assumptions. There is no heat-transfer, stress, creep, fatigue or seizure-force calculation. A reported interference is a geometric prediction.
- Native OCCT writes to stdout are suppressed at file-descriptor level so JSON stays strict. A native crash fails the run instead of producing a passing report. Without `--timeout-s`, in-process runs (`--jobs 1`) rely on external timeouts for hangs. `--jobs` above 1, and any run with `--timeout-s` even at `--jobs 1`, isolates pairs or draws in spawned workers and fails closed on a broken worker. `--timeout-s` limits the parent wait per worker result and kills the workers on expiry; parallel workers are still opt-in rather than the default. The worker supervisor uses only public `multiprocessing` APIs: spawned processes, pipes, `is_alive()`, bounded `join()`, `kill()` and reaping.

## Numerical policy

`numerical_allowance_mm` is an operator assumption, never a certified absolute error on the kernel. `contact_band_mm` decides when a near-zero distance cannot exclude a tiny intersection; `volume_tolerance_mm3` is a reporting cutoff. Specify exactly one clearance: positive `required_gap_mm` or nonnegative `min_clearance_mm`. Positive threshold equality is `BORDERLINE`. Trusted zero gap fails even when the minimum is zero and common volume is zero.

Regression tolerances of 1e-6 mm and 1e-6 mm³ apply only to the ideal cube, sphere and hinge fixtures. They are not general accuracy claims for arbitrary assemblies.

## Status semantics

- `FAIL` means a trustworthy below-threshold or overlapping witness was observed. It does not identify the first physical contact.
- `UNRESOLVED` means no reliable failure was found but something remains unknown, contradictory, borderline or unsampled.
- `SCREENED_UNDER_ASSUMPTIONS` means the adaptive leaves form a complete partition and every leaf cleared the lower-bound test under the stated assumptions. It is not a safety certificate.
- `SAMPLED_ONLY` from uniform mode must never be shown as full travel cleared.

## Dependencies

SweepGauge uses the MIT license. See [third-party notices](../THIRD_PARTY.md) for separately installed dependencies.
