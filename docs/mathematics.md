# Mathematics: absolute poses, certified bounds and interval screening

## Units and conventions

- World coordinates are right-handed millimetres. Every STEP file describes its part in the configuration `q = 0` frame.
- `q` is degrees for revolute inputs, joint waypoints and CSV output; radians appear only inside trigonometry and the OCCT rotation call. Prismatic `q` is millimetres throughout.
- Vectors are **columns**. The exported 4×4 transform is stored **row-major** and applied as `p' = M [x y z 1]ᵀ`. Its last row is `[0 0 0 1]`.
- `u` is the once-normalised unit axis, `o` a world point on the axis, and `v = p − o`.

## Absolute transform

```text
rotation(q):    p' = o + v cos q + (u × v) sin q + u (u · v)(1 − cos q)
translation(q): p' = p + q u
matrix column:  o − R o   (revolute),   q u   (prismatic)
```

Every pose is recomputed from immutable `q = 0` geometry. A previous pose is never transformed again. The native adapter uses `gp_Trsf` plus `gp_Ax1`/`gp_Pnt`/`gp_Dir` and `BRepBuilderAPI_Transform(shape, trsf, True)`. Tests compare this against the independent Rodrigues formula, including an off-origin non-cardinal axis.

A rotation of +90° about +Z sends (1, 0, 0) to (0, 1, 0). About the parallel axis through (10, 2, 0), the point (11, 2, 5) becomes (10, 3, 5). A 5 mm slide along the normalised direction (3, 4, 0) adds (3, 4, 0).

## Interval screening

For an interval `[a, b]` of coordinate width `w = b − a`, a midpoint pose `m = (a + b) / 2`, and a measured solid gap `d(m)`:

```text
prismatic:                  D = w / 2
revolute, α = w / 2:
    0 ≤ α ≤ π  (w ≤ 360°):  D = 2 R sin(α / 2) = 2 R sin(w / 4)
    α > π      (w > 360°):  D = 2 R
lower estimate:             L = max(0, d(m) − e − D)
```

where `R` is a certified enclosing radius of the moving solid about the joint axis and `e` is the operator-supplied numerical allowance. If `L > g` strictly, no pose in the interval can reduce the gap to the required `g`, **under the assumptions**. Equality at `L = g` does not screen.

### Piecewise chord bound

For a point at perpendicular radius `ρ ≤ R` from the joint axis, rotation by an angle difference `φ` from the midpoint moves it by the chord

```text
c(φ) = 2 ρ |sin(φ / 2)|.
```

Inside an interval whose total angular width is `w`, every pose satisfies `|φ| ≤ α = w / 2`. For `0 ≤ φ ≤ α ≤ π`, `sin(φ / 2)` is nondecreasing, so the maximum is `2ρ sin(α / 2)`. For `α > π`, the chord reaches its global maximum `2ρ` at `φ = π` and then decreases; the bound is therefore `2R` for all wider spans, including multi-turn waypoint spans. Radius monotonicity gives `c(φ) ≤ D` for all `ρ ≤ R`. A prismatic slide moves every point by `|q − m| u`, at most `w / 2`.

Derivation of the gap screen. By the reverse triangle inequality, for any moving point `p` and fixed point `f`:

```text
dist(p(q), f) ≥ dist(p(m), f) − |p(q) − p(m)| ≥ d(m) − D.
```

Taking the minimum over all moving and fixed points preserves the inequality, so the solid gap at every pose in the interval is at least `d(m) − D`. Subtracting the allowance `e` gives `L`. A positive `L` above `g` is a conditional screen, not a guarantee: it depends on rigid bodies, a correct fixed axis, a genuine enclosing `R`, a trustworthy measured gap and an adequate `e`.

### Worked example

The rotor has `R ≈ 100.10005 mm`, `g = 0.05 mm`, `e = 10⁻⁶ mm`. For the root interval `[0°, 1°]`, `w = 1° = 0.0174533 rad` and `D = 2 × 100.10005 × sin(0.0043633) ≈ 0.8737 mm`. The midpoint gap at 0.5° is 0.02689 mm, so `L = max(0, 0.02689 − 0.000001 − 0.8737) = 0`; the root cannot be screened. After bisection the leaf `[0°, 0.125°]` has `D ≈ 0.1092 mm`, midpoint gap 0.22761 mm at 0.0625°, and `L ≈ 0.22749 mm > 0.05 mm`: that leaf screens. Intervals near the threshold remain unresolved, and the 0.375° interior overlap is retained as a witness.

## Certified enclosing radius

Let `g(x) = ‖(x − o) × u‖ = dist(x, axis(o, u))`. The map `x ↦ (x − o) × u` is affine in `x`, `‖·‖` is convex, so `g` is convex on `ℝ³`. Consequently:

1. **Maximum over a convex hull is attained at an extreme point.** For any finite set `V` with convex hull `C`, every `x ∈ C` is a convex combination `Σ λ_v v`, hence `g(x) ≤ Σ λ_v g(v) ≤ max_v g(v)`.
2. **Maximum over a triangle is attained at a vertex.** A mesh triangle is the convex hull of its three vertices, so `max_T g = max(g(v₀), g(v₁), g(v₂))`.
3. **Maximum over an axis-aligned box is attained at a corner.** The eight corners are the extreme points of the box.

These facts make every radius below a conservative upper bound, never a sampled estimate.

### Default AABB bound

At `q = 0` the moving shape is enclosed by an axis-aligned box built with `BRepBndLib.Add_s(shape, box, False)` (no triangulation). The maximum of `g` over the eight corners bounds every point of the solid by convexity. The radius is padded by the part's recorded topology tolerance and `10⁻⁶ mm`. A tessellated preview box is never used. For the 0.1 mm sphere at radius 100 mm the result is at least 100.1 mm. If the enclosure is unavailable, rotation classification is prohibited. Explicit `tight_bounds=True` selects the certified tighter paths below; the default path is unchanged and recorded as `aabb_corner`.

### Certified curved B-Rep bound (`tight_bounds=True`)

For polyhedral solids (every face planar and every edge linear) the exact B-Rep vertices are an enclosing point set: the solid lies in their convex hull, so `max_v g(v)` is a valid radius (the "conservative hull" method). The implementation takes the smaller of the AABB corner bound and the vertex bound.

For solids with curved faces, `tight_bounds=True` meshes each shape once with `BRepMesh_IncrementalMesh(shape, 0.01, False, 0.1, True)` (0.01 mm linear deflection, 0.1 rad angular deflection). Every face is processed independently:

- **Planar faces:** the planar mesh adds zero surface margin. Circular trims can extend beyond the mesh chords, so an independent boundary enclosure is required.
- **Analytic curved faces** (`Cylinder`, `Cone`, `Sphere`, `Torus`): OCCT reports each face triangulation's `Deflection()`, the face tolerance `τ_f`, and the maximum incident vertex tolerance `τ_v,f`. The per-face mesh margin is
  `m_f = 1.05 · δ_f + τ_f + τ_v,f`.
  The 5% factor pads the mesh estimate. The proof also uses a separate enclosure, so it does not depend on the reported deflection bounding every unsampled point.
- **Analytic enclosure:** for a ball of centre `c` and radius `r`, `g(x) ≤ g(c) + r` by the triangle inequality. Convexity extends the largest such bound to the convex hull of a collection of balls. A plane region lies inside the hull of its boundary: include line endpoints and balls around full circles for arcs. Cylinder and cone generators are line segments between two end circles over the face's axial parameter range. At each end, diametrically opposite parameters `0, π` give the circle centre and radius. Their two balls enclose the generators by convexity. A sphere fits its own ball; a torus fits a ball of radius `R_major + R_minor`. Call the largest `g(c) + r` for each face `E_f`.
- **Unsupported surfaces, trims or missing meshes:** use `BRepBndLib.AddOptimal(face, box, False, True)` for the placed face in the part frame, padded by `τ_f + τ_v,f + 10⁻⁶ mm`. Replace the face contribution by its padded corner maximum and record `face_optimal_aabb`.
- **Uncertifiable solids:** a single face without a valid enclosure invalidates the whole profile. The solid uses `aabb_fallback` with a reason (`no_faces`, `triangulation_failed`, `triangulation_exception:<Type>`, or `uncertifiable_faces`).

The solid-level certified radius is

```text
ρ_cert = min( ρ_AABB , max_f max(E_f, max_{v ∈ mesh(f)} g(v) + m_f) )
```

with an explicit fallback if the face maximum is non-finite. Taking the minimum of two independently valid upper bounds preserves the bound. The v1 kernel records the method, fallback reason, face count and maximum mesh or local-box margin for curved profiles. Assembly pair precision records the methods and any fallback reasons.

A typical R = 40 mm cylinder has an AABB corner radius of `40√2 ≈ 56.57 mm`; the certified curved radius is about `40.02 mm` including deflection, tolerance and the caller's padding. The `OcctBackend.prepare` path and `analyze(..., tight_bounds=True)` use the same certified radius for the single-axis solver. Default `tight_bounds=False` retains the AABB corner bound and byte-identical baseline outputs.

## LCA-relative assembly bounds

For a pair of parts `A` and `B` in an assembly tree, each part's world transform is `T_X(t)`. Let `L = LCA(A, B)` be their lowest common ancestor and write `T_X = T_L · T_{L→X}` where `T_{L→X}` collects the chain of joint transforms strictly below `L` on the path to `X`.

### Relative-distance invariance

Left multiplication by the rigid transform `T_L` is an isometry:

```text
distance(T_A S_A, T_B S_B)
  = distance(T_L T_{L→A} S_A, T_L T_{L→B} S_B)
  = distance(T_{L→A} S_A, T_{L→B} S_B).
```

Therefore the clearance between `A` and `B` depends only on joints strictly below `L`; any motion at `L` or above (including a common moving ancestor such as a rotating turret carrying both parts) cancels exactly. `_branches(links, A, B)` removes the common prefix of both ancestor chains and keeps only the two distal branch lists. For a pair where one part is an ancestor of the other, the shared prefix through the ancestor cancels and only the descendant's joints remain.

### Chained-joint inequality

For one branch, list the moving joints below `L` in root-to-tip order, with coordinates `q_j(t)` and joint transforms `J_j(q_j)`. Write `M_j` for the rigid transform from below `L` to the tip part at the midpoint pose `m`, keeping all descendants at their midpoint coordinates. Replacing all joint coordinates by their interval image moves every point `p` of the branch tip from `x(m)` to `x(q)`. Decompose the motion into a telescoping sum, replacing one joint at a time from root to tip with descendants held at midpoint:

```text
x(q) − x(m) = Σ_j [ x_j(q) − x_j(m) ],
```

where `x_j` is the point position when all joints upstream of `j` are at `q`, joint `j` is at `q` or `m`, and all joints downstream of `j` are at midpoint coordinates. Each term is a rotation of the whole distal chain about joint `j`'s axis, or a translation along a prismatic axis. Because the distal chain is held at the same midpoint configuration in both endpoints of each term, the radius `ρ_j` used for joint `j` is the maximum distance of the distal chain (evaluated at the midpoint pose of the whole assembly) from joint `j`'s axis line.

For each revolute joint `j` with coordinate half-span `Δ_j = |q_j(hi) − q_j(lo)| / 2`, the chord bound gives `‖x_j(q) − x_j(m)‖ ≤ 2 ρ_j sin(min(Δ_j, 180°)/2)`. For a prismatic joint the term is at most `Δ_j`. The triangle inequality then yields the branch displacement bound

```text
D_branch = Σ_{j revolute} 2 ρ_j sin(min(Δ_j, π) / 2)  +  Σ_{j prismatic} Δ_j ,
```

with `ρ_j` computed using the certified curved/polyhedral radius when `tight_bounds=True` and the AABB corner radius otherwise, plus the part topology tolerance and `10⁻⁶ mm`. The pair displacement bound is `D_pair = D_branch(A) + D_branch(B)`; because both branches are already expressed in the common `L` frame, relative distance can change by at most `D_pair` by the triangle inequality:

```text
|d(q) − d(m)| ≤ D_pair
⟹  d(q) ≥ d(m) − D_pair   for every pose q in the interval.
```

Each joint's radius is recomputed at the midpoint pose (its axis and distal chain move with upstream joints), which would be needlessly loose if a full distal reach were reused; the midpoint distal chain is the correct reference for the telescoping decomposition. The same inequality is validated in `tests/unit/test_chain_bounds.py` against dense 2-DOF and 3-DOF serial-chain oracle sweeps and an LCA moving-ancestor cancellation test.

Adaptive assembly classification uses this bound in the same way as the single-axis case: for interval endpoints and midpoint, if the midpoint is clear and `d(m) − D_pair − allowance > required_gap`, the interval screens; otherwise it bisects until the depth or pose budget stops it, producing an `UNRESOLVED`/`BUDGET_SHORTFALL` leaf rather than a false screen. Budget starvation and depth termination are always explicit.

## Planning and evidence rules

- Uniform mode evaluates `i = 0…n` at `a + (b − a)i / n` and reports sampled findings only. Its leaves are always `UNSCREENED_UNIFORM`; a clear uniform result is `SAMPLED_ONLY`, never a green travel clearance.
- Adaptive mode evaluates both endpoints, then breadth-first bisects with increasing start coordinate as tie breaker. Sample keys are exact rationals so midpoints never collide at floating precision.
- Every reliable below-threshold or positive-volume witness is retained, including parent intervals and endpoints shared by neighbours. The first threshold violation and the first positive-volume witness are reported separately; neither is named the physical contact onset.
- A midpoint with reliable positive common volume becomes a `WITNESS` leaf. A below-threshold gap without confirmed volume keeps subdividing where possible; at a terminal limit it becomes a `WITNESS` with the stopping reason.
- Exact surface kiss (`gap == 0`, zero overlap volume) is deterministic: the threshold classifier treats exact `gap == 0` as below any positive requirement, so a kiss cannot silently screen as clear. `min_clearance_mm >= 0` policies never weaken `FAIL` into `SCREENED`.
- Errors, contradictions and unreliable gaps never screen. Terminal leaves that cannot be screened are `UNRESOLVED` with a specific reason (depth, min span, budget, numeric resolution, unknown radius or contradictory evidence).
- Leaves form an exact partition of the requested range with no positive-width gaps or overlaps, checked with rational arithmetic before the result is returned. Budget exhaustion at a leaf carries explicit budget/depth evidence.

## What the bound does not establish

It is not continuous collision detection, not a certified OCCT error bound, and not a claim of monotonicity or a unique onset. A bracket between two samples may contain several crossings. A denser grid is not proof; it is a different sample set. An underestimated radius can produce a false screen, which is why every enclosure is derived from solid geometry with a recorded method/fallback and why fallback paths are never presented as certified curved bounds. Thermal scaling is treated as a static pre-pose isothermal change with its own uncertainty allowance documented in `docs/materials-thermo.md`; transient heat transfer, gradients, creep, stress and contact mechanics are outside this model.
