# Mathematics: absolute poses and interval bounds

## Units and conventions

- World coordinates are right-handed, millimetres. Both STEP files describe the configuration `q = 0`.
- `q` is degrees for revolute input, output and CSV; radians appear only inside trig and the OCCT rotation call. Prismatic `q` is millimetres throughout.
- Vectors are **columns**. The exported 4×4 transform is stored **row-major** and applied as `p' = M [x y z 1]ᵀ`. Its last row is `[0 0 0 1]`.
- `u` is the once-normalized unit axis, `o` a world point on the axis, `v = p − o`.

## Absolute transform

```text
rotation(q):    p' = o + v cos q + (u × v) sin q + u (u · v)(1 − cos q)
translation(q): p' = p + q u
matrix column:  o − R o   (revolute),   q u   (prismatic)
```

Every pose is recomputed from the immutable q=0 geometry. The previous pose is never transformed again. The native adapter uses `gp_Trsf` + `gp_Ax1`/`gp_Pnt`/`gp_Dir` + `BRepBuilderAPI_Transform(shape, trsf, True)`. Tests compare this against the independent Rodrigues formula, including an off-origin non-cardinal axis.

A rotation of +90° about +Z sends (1,0,0) to (0,1,0). About the parallel axis through (10,2,0), (11,2,5) becomes (10,3,5). A 5 mm slide along (3,4,0) adds exactly (3,4,0).

## Why an interval can be screened

For an interval `[a,b]` of width `w`, a midpoint pose `m = (a+b)/2`, and a measured solid gap `d(m)`:

```text
revolute, 0 ≤ w ≤ 2π:  D = 2 R sin(w/4)
prismatic:             D = (b − a)/2
lower estimate:        L = max(0, d(m) − e − D)
```

where `R` encloses the maximum perpendicular distance of any point of the moving solid from the axis, and `e` is the operator-supplied numerical allowance. If `L > g` strictly, no pose in the interval can reduce the gap to the required `g`, **under the assumptions**.

Derivation. For any world point `p` of the moving solid, `|p(q) − p(m)| ≤ D`: the farthest angular departure from the midpoint is `w/2`, and the chord of a circle of radius at most `R` subtending angle `w/2` is `2R sin((w/2)/2) = 2R sin(w/4)`. For a unit-axis slide the displacement is exactly `|q − m| ≤ w/2`. By the reverse triangle inequality, for any fixed point `f`:

```text
dist(p(q), f) ≥ dist(p(m), f) − |p(q) − p(m)| ≥ d(m) − D
```

Taking the minimum over all moving points and all fixed points preserves the bound: the solid gap at every pose in the interval is at least `d(m) − D`. Subtracting the assumed allowance `e` gives `L`. A positive `L` above `g` is a screen, not a guarantee: it depends on rigid bodies, a correct fixed axis, a genuine enclosing `R`, a trustworthy gap and an adequate `e`.

### Worked example

The rotor has `R ≈ 100.10005 mm`, `g = 0.05 mm`, `e = 10⁻⁶ mm`. For the root interval `[0°, 1°]`, `w = 1° = 0.0174533 rad` and `D = 2 × 100.10005 × sin(0.0043633) ≈ 0.8737 mm`. The midpoint gap at 0.5° is 0.02689 mm, so `L = max(0, 0.02689 − 0.000001 − 0.8737) = 0`; the root cannot be screened. After bisection the leaf `[0°, 0.125°]` has `D ≈ 0.1092 mm`, midpoint gap 0.22761 mm at 0.0625°, and `L ≈ 0.22749 mm > 0.05 mm`: that leaf is screened. Intervals near the threshold remain unresolved, and the 0.375° interior overlap is retained as a witness.

### Enclosing radius

At q=0 the moving shape is enclosed by an axis-aligned box built with `BRepBndLib.Add_s(shape, box, False)` (triangulation disabled). For each of the eight corners `c`, compute `‖(c − o) × u‖`; the maximum bounds every point of the solid because that norm is convex on a convex box. The radius is expanded by the model tolerance and `10⁻⁶ mm`. A tessellated preview box is never used. For the 0.1 mm sphere at radius 100 mm the result is ≥ 100.1 mm. If the enclosure is unavailable, rotation classification is prohibited.

## Planning and evidence rules

- Uniform mode evaluates `i = 0…n` at `a + (b−a)i/n` and reports sampled findings only. Its leaves are always `UNSCREENED_UNIFORM`; a clear uniform result is `SAMPLED_ONLY`, never a green travel clearance.
- Adaptive mode evaluates both endpoints, then breadth-first bisects with increasing start coordinate as tie breaker. Sample keys are exact rationals so midpoints never collide at floating precision.
- Every reliable below-threshold or positive-volume witness is retained, including parent intervals and endpoints shared by neighbours. The first threshold violation and the first positive-volume witness are reported separately; neither is named the physical contact onset.
- A midpoint with reliable positive common volume becomes a `WITNESS` leaf. A below-threshold gap without confirmed volume keeps subdividing where possible; at a terminal limit it becomes a `WITNESS` with the stopping reason.
- Errors, contradictions and unreliable gaps never screen. Terminal leaves that cannot be screened are `UNRESOLVED` with a specific reason (depth, min span, budget, numeric resolution, unknown radius or contradictory evidence).
- Leaves form an exact partition of the requested range with no positive-width gaps or overlaps, checked with rational arithmetic before the result is returned.

## What the bound does not establish

It is not continuous collision detection, not a certified OCCT error bound, and not a claim of monotonicity or a unique onset. A bracket between two samples may contain several crossings. A denser grid is not proof; it is a different sample set. An underestimated radius can produce a false screen, which is why the enclosure is derived from the solid's geometry and recorded in the report.
