# Synthetic CAD rod-end clevis

The two `check.yaml` files exercise one 145 mm slide and three unordered pairs. The offset bracket in `cylinder_clvis` interferes with the moving pin. In `cylinder_clvis_fixed` the bracket bore is centered. Run `python scripts/realworld_gate.py` from the source root. Recreate both fixtures with `python benchmarks/realworld/generate.py --out new-folder`. Use a fresh path. Headers may differ on regeneration.

CylinderBody ends at X = 70 mm. The moving rod starts at X = 75 mm. RodClevis includes a fused pin, so this study does not evaluate a separate press fit. The older standalone Pin.step files are unused references. The generator emits just the three active solids per design. Mechanical units are millimetres throughout.

At full extension the pin reaches X = 405 mm. A slot clears its left half through the plate. On the right, a pin of radius r = 4.05 in a bore of radius R = 4.20 with center offset d = 0.30 leaves a crescent of interference. The common chord lies at distance x = (R² − r² − d²)/(2d) from the pin center toward the interference. With segment area S(r,x) = r² acos(x/r) − x sqrt(r² − x²), the common volume is 12 × (S(r,x) − S(R,x+d))/2 = 5.082909 mm³. The factor of one half accounts for the slot.

The centered gap is 0.15 mm. After the required 0.10 mm gap, 0.05 mm remains at alignment. The minimum screened path reserve is smaller because it also subtracts interval motion and numerical allowance. The reference run produced approximately 0.008338 mm. The regression floor is 0.002 mm. See the [comparison guide](../../docs/assembly-comparison.md).

This is generated synthetic CAD with an analytic check. The directory name `benchmarks/realworld` is a historical path. Physical validation remains pending.
