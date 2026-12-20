# Multi-joint mechanisms and assembly interference

Use a v2 manifest for an assembly with two to 32 rigid parts. Each file contains one closed millimetre STEP solid with its zero-pose placement baked into a **common world frame**. This workflow does not infer joints or extract parts from a single assembly STEP file. Existing pair checks, comparisons, manufacturing bounds and relocation searches use v1 inputs.

## First run

```sh
python -m sweepgauge example cell --out cell
python -m sweepgauge assembly cell/check.yaml --out original --json
python -m sweepgauge assembly cell/revised.yaml --out revised --json
```

Expect the original to exit 1. Open `original/report.html`, select Gate / Tool and use **Critical pose**. Drag to orbit, scroll to zoom and use **Isolate pair** to hide the other links. The highlighted parts are the selected pair. The colours do not encode a continuous collision test. Playback and triangulation are illustrative. The measurements come from the solid kernel. The corrected example should exit 0.

## Manifest

```yaml
schema_version: 2
name: TransferCell
units: mm
parts:
  - {id: Base, file: base.step, joint: {kind: fixed}}
  - id: Arm
    file: arm.step
    parent: Base
    joint: {kind: revolute, origin_mm: [0, 0, 0], axis: [0, 0, 1], values_deg: [0, 180]}
  - id: Slide
    file: slide.step
    parent: Arm
    joint: {kind: prismatic, axis: [1, 0, 0], values_mm: [0, 8]}
  - {id: Tool, file: tool.step, parent: Slide, joint: {kind: fixed}}
  - id: Gate
    file: gate.step
    parent: Base
    joint: {kind: prismatic, axis: [1, 0, 0], values_mm: [6, -6]}
sampling: {max_depth: 10, max_poses_per_pair: 257}
checks:
  required_gap_mm: 0.5
  numerical_allowance_mm: 0.000001
  contact_band_mm: 0.000001
  volume_tolerance_mm3: 0.000000001
```

- Use unique identifiers beginning with an ASCII letter followed by letters, digits, underscores or hyphens, up to 64 characters. Case-only duplicates are rejected. Parent references match case exactly. Omit parent to attach to the world. Input order is immaterial. Cycles and unknown parents are rejected.
- Joint axes and pivots are expressed in the **zero-pose world frame**. A child inherits its parent's transformation. A fixed joint locks its part to the parent. A prismatic coordinate is a signed displacement in mm. A revolute coordinate is a signed right-handed angle in degrees. At zero all transforms are identity. Coordinates at the start may be nonzero.
- All moving joints supply the same number of waypoints, from 2 through 65. At integer t the corresponding coordinates apply. Between consecutive integers interpolate linearly. A constant segment holds a joint still. Decreasing values reverse direction. Angles are unwrapped so a full turn uses 0 to 360. All-fixed scenes use one stationary segment.
- Sampling is adaptive per pair. Depth ranges from 0 to 16. Supply at least twice the segment count plus one pose per pair, up to 4097. Pair count times the per-pair budget may not exceed 100000. These limits bound queries, not wall time or the cost of native geometry operations.
- The [JSON Schema](../schemas/assembly-v2.json) checks structure. The runtime also checks file confinement, IDs, graph validity, limits, coordinate counts and STEP precision. Use trusted CAD in an isolated environment.

## Evidence and decision

Every unordered pair is checked, including stationary pairs, adjacent links and rigid attachments. There are no implicit exemptions for mating surfaces. Design contacts also trigger the configured positive gap rule. The check applies to the specified coordinated path only. Independent combinations of joint values, closed kinematic loops, deformation and physical safety are outside scope.

For each part, compose the parent world matrix with the joint's absolute home-frame matrix using column vectors. Cancel the common ancestor chain for each pair because a shared rigid motion preserves distance. At the midpoint, bound displacement for the remaining branch one joint at a time, replacing the ancestors first. Downstream joints are still at their midpoint coordinates at each replacement. A translation contributes half the segment's displacement over the current interval. A rotation contributes at most `2 R sin(min(|Δθ| / 2, π) / 2)` with angles in radians. R bounds distances from the pivot to all eight transformed corners of the midpoint part box, including a tolerance pad. The cap uses the diameter for a half-excursion of 180 degrees or more.

Sum both branches' bounds and subtract that sum and the numerical allowance from the midpoint gap. A leaf screens only if this estimate strictly exceeds the required gap, the endpoint and midpoint measurements are reliable and above threshold, and the endpoint gaps are consistent with the bound. Seed all waypoints and segment midpoints, then subdivide uncertain intervals breadth-first. Borderline samples, numerical contradictions and exhausted budgets stay unresolved. A reliable failure witness ends refinement of its interval. The check continues through other pairs. The method does not enumerate every collision time, estimate first contact or guarantee a global maximum overlap.

| Exit | Meaning |
|---|---|
| 0 | Every interval of every pair screened under assumptions |
| 1 | At least one reliable overlap or below-gap sample, even if other pairs are unresolved |
| 2 | Invalid manifest, import, precision or operational error |
| 3 | No reliable failure but at least one unresolved pair |

## Artifacts and API

The output folder must be new. `pairs.csv` summarizes all pairs. `result.json` contains the motion, checks, STEP hashes, measurements, interval partition, representative transforms and witness evidence. Each pair selects a reliable failure first, preferring overlap, then the largest measured overlap volume or smallest available gap. Unresolved pairs also require inspection of their interval states. `pose/` holds **one** complete world-frame export at the representative pair's selected coordinate. Other pairs can have different critical coordinates. Keep the folder together. Reports embed geometry. A display mesh over the viewer budget may be omitted while the numerical report remains available.

```python
from pathlib import Path
from sweepgauge import analyze_assembly, load_assembly

model = load_assembly("cell/check.yaml")
print(model.transforms(0.5)["Tool"])
result = analyze_assembly(model, out=Path("cell-api-review"))
print(result["status"], result["counts"])
```

## Independent example check

At t = 0.5 the arm rotates 90 degrees and the slide extends 4 mm. The tool occupies X from −1 to 1, Y from 20 to 24 and Z from 6 to 8 mm. The gate occupies X from 0 to 4, Y from 20 to 28 and Z from 6 to 8 mm. The intersection measures 1 × 4 × 2 = 8 mm³. Endpoint separations are √397 and √685 mm. Raising the gate's lower face to Z = 10 mm leaves at least 2 mm of vertical separation from the tool. This is an idealized geometry benchmark. Physical assemblies and manufacturing variation require separate validation.
