# Multi-joint mechanisms and assembly interference

Use a v2 manifest for an assembly with two to 32 rigid parts. Each file contains one closed millimetre STEP solid with its zero-pose placement baked into a **common world frame**. Joints are never inferred: use `import-assembly` to place a multi-solid AP203/AP214/AP242 file, then author axes and waypoints yourself. Existing pair checks, comparisons, manufacturing bounds and relocation searches use v1 inputs.

## First run

```sh
python -m sweepgauge example cell --out cell
python -m sweepgauge assembly cell/check.yaml --out original --json
python -m sweepgauge assembly cell/revised.yaml --out revised --json
```

Expect the original to exit 1. Open `original/report.html`, select Gate / Tool and use **Critical pose**. Drag to orbit, scroll to zoom and use **Isolate pair** to hide the other links. The highlighted parts are the selected pair. The colours do not encode a continuous collision test. Playback and triangulation are illustrative. The measurements come from the solid kernel. The corrected example should exit 0.

## Importing a multi-solid STEP assembly

```sh
python -m sweepgauge import-assembly assembly.step --out imported --name MyAssembly --json
python -m sweepgauge assembly imported/check.yaml --out review --json
```

`import-assembly` reads XDE/AP242 product structure with `STEPCAFControl_Reader`, composes parent placements down to every solid occurrence and writes one world-frame single-solid STEP file per occurrence under `parts/<id>.step`. It requires explicit millimetre units, accepts 2 to 32 solid occurrences and rejects stray faces, shells, wires or an invalid solid rather than dropping them. IDs come from XDE names, sanitized to the identifier pattern and deduplicated case-insensitively with numeric suffixes in deterministic traversal order. `import.json` records input and output hashes, units, deterministic XDE label entries and name paths, volumes, world AABBs and tolerance evidence. The generated `check.yaml` lists every part as `parent: null` with `joint: {kind: fixed}` and a conservative numerical allowance covering the worst pairwise tolerance floor. **No joint motion is invented**: edit the manifest to add revolute or prismatic joints and waypoints before sweeping. The tool self-checks the generated manifest with `load_assembly()` before it commits the new output directory atomically. Tests use synthetic same-kernel OCCT exports; interoperability with external CAD exporters is not claimed. Python callers can use `sweepgauge.import_assembly(path, out, name=None)`.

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

For each part, compose the parent world matrix with the joint's absolute home-frame matrix using column vectors. Cancel the common ancestor chain for each pair because a shared rigid motion preserves distance. At the midpoint, bound displacement for the remaining branch one joint at a time, replacing the ancestors first. Downstream joints are still at their midpoint coordinates at each replacement. A translation contributes half the segment's displacement over the current interval. A rotation contributes at most `2 R sin(min(|Δθ| / 2, π) / 2)` with angles in radians. R bounds distances from the pivot to all eight transformed corners of the midpoint part box, including a tolerance pad; with opt-in `tight_bounds=True` on an all-planar/all-linear solid, the exact vertices of its convex hull replace the box corners. The cap uses the diameter for a half-excursion of 180 degrees or more.

Sum both branches' bounds and subtract that sum and the numerical allowance from the midpoint gap. A leaf screens only if this estimate strictly exceeds the required gap, the endpoint and midpoint measurements are reliable and above threshold, and the endpoint gaps are consistent with the bound. Seed all waypoints and segment midpoints, then subdivide uncertain intervals breadth-first. Borderline samples, numerical contradictions and exhausted budgets stay unresolved. A reliable failure witness ends refinement of its interval. The check continues through other pairs. The method does not enumerate every collision time, estimate first contact or guarantee a global maximum overlap.

The default radius uses tolerance-expanded AABB corners. Opt in with `assembly ... --tight-bounds` or `analyze_assembly(..., tight_bounds=True)` for exact polyhedral vertices and [curved enclosures](mathematics.md) with AABB fallback. `assembly-compare --tight-bounds` applies this to both revisions. Inspect `reach_bounds.methods`, each part's `reach_bound_method` and pair `precision` for the chosen method and fallback evidence. RSS fields are advisory; `budget_mm`, `target_mm` and `margin_mm` use the additive stack. Use [thermal](materials-thermo.md) to evaluate material expansion; ordinary assembly runs use the reference geometry.

| Exit | Meaning |
|---|---|
| 0 | Every interval of every pair screened under assumptions |
| 1 | At least one reliable overlap or below-gap sample, even if other pairs are unresolved |
| 2 | Invalid manifest, import, precision or operational error |
| 3 | No nominal failure but at least one unresolved pair or budget shortfall |

## Artifacts and API

The output folder must be new. `pairs.csv` summarizes all pairs. `result.json` contains the motion, checks, STEP hashes, measurements, interval partition, representative transforms and witness evidence. Each pair selects a reliable failure first, preferring overlap, then the largest measured overlap volume or smallest available gap. Unresolved pairs also require inspection of their interval states. `pose/` holds **one** complete world-frame export at the representative pair's selected coordinate. Other pairs can have different critical coordinates. Keep the folder together. Reports embed geometry. A display mesh over the viewer budget may be omitted while the numerical report remains available.

`--jobs` (1 to 64, default 1) checks pairs in spawned worker processes when set above 1. `--jobs 1` runs in-process unless `--timeout-s` is supplied, in which case pair checks also use a spawned worker so the timeout can kill a hung query. The supervisor uses only public `multiprocessing` process and pipe APIs; it tracks per-task deadlines, kills and reaps every child on timeout or crash, and never reads private executor internals. Results keep the same pair order and values as a sequential run. Each spawned worker loads the STEP files itself, so worker runs trade memory and startup time for wall time. A terminated worker fails the study with `WORKER_FAILED` rather than returning a partial pass. `--timeout-s` limits how long the parent waits for each worker result; on expiry it kills the workers and fails closed with `WORKER_TIMEOUT`. Without `--timeout-s`, in-process hangs rely on external timeouts.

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


## Assembly tolerances

Run `python -m sweepgauge example cell --out cell`. The optional top-level mapping in `cell/toleranced.yaml` gives **absolute one-sided bounds** for each ID. If omitted, all terms are zero. When present, include every ID exactly once and all three fields even for zeros. The loader enforces joint compatibility and ID coverage beyond the JSON schema.

```yaml
tolerances:
  Base: {material_mm: 0.03, mount_mm: 0.01, index_deg: 0}
  Arm: {material_mm: 0.03, mount_mm: 0.01, index_deg: 0.05}
  Slide: {material_mm: 0.03, mount_mm: 0.01, index_deg: 0}
  Tool: {material_mm: 0.03, mount_mm: 0.01, index_deg: 0}
  Gate: {material_mm: 0.48, mount_mm: 0.04, index_deg: 0}
```

- `material_mm` bounds outward geometry variation of this solid alone. Every actual material point must lie within this distance of nominal material in its own frame.
- `mount_mm` bounds the Euclidean magnitude of a rigid translation of the link and its descendants. Convert independent Cartesian bounds to the diagonal of their box first.
- `index_deg` bounds rotation about the specified revolute axis, up to 180 degrees. Use zero for fixed and prismatic joints. Millimetre bounds run from zero to one million.

For each pair, sum the two material terms. Remove shared rigid ancestors from both paths and add each remaining mount bound. Add `2 R sin(index_deg * pi / 360)` for each remaining revolute error. To bound reach R over the entire path, start at the tip box and work back; Python API callers using `tight_bounds=True` may use the exact vertex hull for planar/linear tip solids, with curved solids keeping the box. Take the farthest point from the nearest rotary pivot, add distances between successive pivots up to the joint in question and include the maximum absolute coordinate of every downstream slide. Add the tip topology allowance and 0.000001 mm padding. This follows by the triangle inequality since a rotation preserves distance to its own pivot. Introducing errors from root to tip leaves descendants nominal at each replacement. Shared motion cancels only if the same rigid error acts on both bodies. Do not use this model for independent bearing play on a shared frame, axis tilt, compliance or statistical yield.

The expanded target equals the required gap plus that sum. Numerical allowance remains separate. A screened expanded path also screens nominally. Otherwise a nonzero stack triggers an independent nominal check with the same per-pass pose budget. A nominal `FAIL` takes priority. `BUDGET_SHORTFALL` means a nominally screened pair has reliable evidence below the expanded target. It does not predict a manufactured collision. Remaining uncertainty returns `UNRESOLVED`. Both latter statuses exit 3. Read the counts for mixed cases. Equality stays borderline. The evidence records the expanded intervals, nominal rerun when needed, and a critical sample prioritizing nominal failure.

The matrix in `report.html` selects a pair and jumps to its critical pose. The strip gives its adaptive intervals in order. For screened intervals the reserve in `heatmap.csv` is the midpoint gap less the displacement bound, numerical allowance and expanded target. The matrix shows the lowest such reserve for fully screened pairs. Unknown reserves are blank in CSV. Check exact values in JSON before rounding. A red cell indicates a nominal failure sample somewhere in that interval. Amber indicates a budget shortfall. Grey requires inspection. These are pair and path maps, with no interpolation of distances on mesh surfaces.

## Search for design changes

```text
python -m sweepgauge resolve cell/toleranced.yaml --part Gate --direction 0 0 1 --step-mm 1 --steps 5 --out resolved --json
python -m sweepgauge assembly resolved/solution/design.json --out fresh-check
```

Repeat `--part` to permit multiple leaves and `--direction` for additional rays shared by those leaves. Each permitted leaf stays put or translates its zero-pose STEP geometry along one normalized ray. The joints and their trajectories stay unchanged. Moves therefore rotate with the part during motion. Review mount fit, functional alignment, strength, travel limits and surrounding equipment separately.

The total number of increments across all leaves cannot exceed `--steps` (1 to 128). The minimum increment is 0.000001 mm and total travel is capped at one million mm. At most 128 nonzero combinations are accepted. The search tests zero first, then all combinations by increasing total displacement. Ties favor greater minimum screened reserve, then enumeration order. Every trial uses reimported STEP, verifies volumes and shifted extents, recomputes the stacks and checks all pairs. The exported winner gets a fresh check. Runtime grows with candidate count, pair count and interval refinement. Limit the permitted moves accordingly.

`search.json` lists tested trials, blocking pairs and the selected moves. `before/` contains the baseline. Success adds `solution/design.json`, independent STEP files and `solution/evidence/`. Exit 3 with `NO_SCREENED_DESIGN` leaves no solution. This says nothing about untested motions, continuous optimality or feasibility outside the grid. Exit 2 signals an input or execution error. Keep the generated folders private if the source geometry is confidential.
