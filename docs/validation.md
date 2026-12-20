# Validation evidence

Run the full suite using [the contributor guide](../CONTRIBUTING.md). The following reference values are from the synthetic design fixtures. Report paths illustrate local outputs when generated with those directory names.

## Fixture acceptance table

| Fixture | Independent expected | Actual | Verdict | Artifact |
|---|---|---|---|---|
| Box round trip | 6 mm³ | 6.0 mm³ | pass | integration test |
| Slider q=3.25 | gap 0, volume 1 mm³ | 0, 1.0 | pass | `reports/slider/report.html` |
| Rotor 0° | gap 0.44577070115 mm | 0.44577070115 mm | pass | `reports/rotor/report.html` |
| Rotor 0.375° | volume ≈ 0.003914857 mm³ | 0.003914857 mm³ | FAIL witness | pose export |
| Control alignment | gap 0.8 mm | sampled min > 0.8 mm | SCREENED | `reports/control/report.html` |
| Hinge 90° | volume 8 mm³, gap 0 | 0 / overlap witness | FAIL | `reports/hinge/report.html` |
| Revised hinge | reach limit ≈ 42.012 mm, stop at 51 mm | min sampled gap 9.0 mm | SCREENED | `reports/hinge-revised/report.html` |

The analytic functions used to generate expected values live only in tests; they are never fallbacks in the product.


## Scope

- Unit tests cover motion, policy boundaries, interval planning, parsing and output.
- Integration tests exercise native STEP measurements, pose round trips, model tolerance rejection and the viewer. FreeCAD exports provide another authoring path using the same kernel family.
- The latch fixtures include a rejected faceted representation and a supported advanced representation. A rejected input must never become a successful screen.
- The field kit has synthetic workflow tests. No physical fit, human pilot, field accuracy or safety conclusion follows from these results.
- Run the installed-wheel smoke test in [release checks](release-readiness.md) to exercise the shipped code without importing the checkout.
