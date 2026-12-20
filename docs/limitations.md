# Limitations and assumptions

## Scope

- Version 1 accepts exactly one solid in each of two STEP files, in a common world frame. Multi-solid assemblies, automatic joint inference, XDE assembly labels, topology picking and automatic transforms are out of scope. An XDE loader interface is a future boundary, not a feature.
- Pair studies use one axis. The [assembly command](assemblies.md) supports multiple synchronized axes with one solid per file. No closed-loop constraint solver, exhaustive independent joint-space search, dynamics, torque, deformation, cable routing, statistical or GD&T tolerance analysis, friction, gears, certification or safety judgment.
- No mesh backend, GPU requirement, desktop CAD editor, network at runtime, accounts, telemetry, cloud hosting or AI inference. The core runs on CPU.

## Geometry and kernel

- Results come from one OCCT version (`cadquery-ocp-novtk==8.0.1.1.0`). Same-kernel STEP round trips demonstrate internal consistency, not interoperability with another exporter. Test coverage includes FreeCAD exports and synthetic planar STEP fixtures. Arbitrary exporters remain unverified.
- STEP import requires an explicit millimetre declaration. Files in other units are rejected without conversion; YAML `units:` never overrides file units.
- Tiny interference can be hidden by coarse sampling. A uniform pass only certifies the sampled coordinates (`SAMPLED_ONLY`). An adaptive pass screens intervals only using the documented chord bound and operator allowance.
- The unsigned distance from `BRepExtrema` does not give penetration depth. Positive common volume and a positive surface distance at the same pose are retained as contradictory evidence and marked indeterminate.
- Model tolerance, triangulation state and surface quality affect OCCT results. Files with inconsistent or excessive model tolerance should be treated as uncertain; the tool reports what it saw rather than presenting high precision.
- Non-unique minima get a deterministic witness where available. Missing witnesses are reported with a reason; points are never invented for overlap or containment.
- The enclosing radius comes from a tolerance-expanded AABB, so it can be loose. A loose bound only costs extra sampling; an underestimated bound would be unsafe, which is why it is derived from geometry and recorded.
- Native OCCT writes to stdout are suppressed at file-descriptor level so JSON stays strict. Native crashes or hangs must not leave a passing report; CI uses finite timeouts. A worker-process timeout is a future reliability improvement if a crash is observed.

## Numerical policy

`numerical_allowance_mm` is an operator assumption, never a certified absolute error on the kernel. `contact_band_mm` decides when a near-zero distance cannot exclude a tiny intersection; `volume_tolerance_mm3` is a reporting cutoff; `required_gap_mm` is the engineering requirement. These four quantities have distinct meanings and units. Equality at the decision boundary is deliberately `BORDERLINE`, not a pass.

Regression tolerances of 1e-6 mm and 1e-6 mm³ apply only to the ideal cube, sphere and hinge fixtures. They are not general accuracy claims for arbitrary assemblies.

## Status semantics

- `FAIL` means a trustworthy below-threshold or overlapping witness was observed. It does not identify the first physical contact.
- `UNRESOLVED` means no reliable failure was found but something remains unknown, contradictory, borderline or unsampled.
- `SCREENED_UNDER_ASSUMPTIONS` means the adaptive leaves form a complete partition and every leaf cleared the lower-bound test under the stated assumptions. It is not a safety certificate.
- `SAMPLED_ONLY` from uniform mode must never be shown as full travel cleared.

## Dependencies

SweepGauge uses the MIT license. See [third-party notices](../THIRD_PARTY.md) for separately installed dependencies.
