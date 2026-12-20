# Blind pilot exercises (proposals only)

No participant has been contacted and no data has been collected. These sheets contain no answer key. The expected results are kept separate below for the facilitator.

## Participant sheet A — rotor revision

You have `pin.step`, `obstacle.step` and a config with required gap 0.05 mm. One revised obstacle file is also supplied.

1. Set up the locally built wheel in a fresh environment and run `doctor --json`. Record setup time and every intervention.
2. Run `validate` on the first config. Report what the tool says about units, solids and bounding ranges.
3. Run `check --json` and save the offline report. Write down the status, exit code, smallest measured gap, first sampled failure coordinate and unresolved count **before** opening the chart.
4. Use the reproducible `pose` command from the report to export the witness. Open both exported STEP parts in your CAD editor in the same world frame and describe what you see.
5. Switch the config to the revised obstacle and rerun. Explain what changed, what stayed uncertain, and whether the result would change a merge decision.
6. State which result you would trust without further inspection and why.

## Participant sheet B — own permitted pair

Use a pair of your own parts that you are allowed to share locally. Export each as one solid in the original assembly frame, choose one axis and a clearance requirement, then repeat steps 2–6. Do not upload files anywhere.

## facilitator-only expectations (do not show to participants)

For the supplied rotor, the correct first run is `FAIL`, exit 1. A positive-volume witness exists near 0.375°, inside the analytic window 0.25540842°–0.48459158°, while the first below-threshold sample is near 0.2285°. The revised clear pair should reach `SCREENED_UNDER_ASSUMPTIONS`, exit 0. These are analytic/native synthetic facts, not physical measurements. Do not reveal them before the participant records their own reading.

## Measures to record with permission only

Setup minutes; number of interventions; agreement with the participant's CAD inspection; false positives; unresolved cases; whether the output changed a decision; willingness to reuse. Compare the same task with a short Runout pose script using mesh refinement, using the same inputs and recording actual versions. Compare verdicts only for compatible thresholds and sample policies; do not subtract incompatible quantities.

## Future physical study (not performed)

Propose a passive, hand-operated hinge with measured dimensions, an angle reference, stated measurement resolution, alignment error, play and repeated approach directions. Record CAD prediction, observed contact bracket and uncertainty separately. Do not energize equipment, fabricate anything, infer a safety rating or claim that tests took place. Add at least one independent STEP exporter interoperability check: same design, different exporter, verified units and placements. Same-kernel round trips show internal consistency only.
