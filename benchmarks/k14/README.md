# K14 · First contact on a tabletop

**Goal.** Test whether a rigid-body model predicts when a straight strip first touches a round stop. Record observations before opening any model or prediction. This passive exercise tests geometry only. It does not measure strength, torque, wear or a safe travel limit.

## Gather the parts

- Three A4 sheets, a printer, a millimetre ruler, a straightedge and a pen. A caliper is useful for the stop and strip. A phone photo straight down helps audit the reading.
- Flat backing card, stiff smooth card about 1–2 mm thick for the strip, glue, removable tape, scissors and a split paper fastener. Use a hole punch sized for the fastener if available.
- One rigid, round, straight-sided object 18–30 mm across. A smooth cylindrical cap or spacer is ideal. Avoid tapered sides, flanges, knurling and an uneven rim. The side must reach the full thickness of the strip. Keep adhesive underneath the stop and away from the contact surface.

No motor, power, laser, machining or 3D printer is needed. Work on a flat table with space for a complete turn. Nothing should be under spring tension.

## 1 · Print and measure

1. Print Print-K14.pdf on **A4 landscape, single-sided, 100% / actual size** with Fit disabled. Verify the two 100 mm bars on EACH of pages 1 and 2 between the centers of their end ticks. Record the four lengths before cutting. If any is outside 99.5–100.5 mm, reprint. Use a ruler precise enough to judge this. Keep page 3 for raw observations.
2. Cut out only the strip region of page 2, glue it flat to stiff card and trim to the outside rectangle. Keep the rest of the page as the linear track. Nominal outside dimensions are 122 × 20 mm. The center of P is 12 mm from the rear edge. Keep the pointed line INSIDE the rectangle. Do not trim the tip into an arrow.
3. With the pointer facing right, measure full length, P to right end, and perpendicular distances from the printed centerline to the top and bottom edges near the stop location. Check both long edges for straightness. The pivot center must lie on this line. Reject a visibly crooked strip. Measure the stop diameter across several directions at contact height. If it is visibly oval or exceeds your error allowance across directions, change the stop.
4. Place a narrow mark on the stop's top center or find the midpoint between its outer edges. For A measure the actual center coordinates from P. Right is positive X, up is positive Y. For B measure the direct distance from P to the center. For C measure the horizontal distance from the rear zero line to the center. The printed concentric circles are centering aids, not a requirement to match the dark ring. Check alignment before AND after contact.

## 2 · Run the slide before making the pivot hole

1. Tape the track flat. Put a straightedge just above the upper green guide, parallel to it and ending before C. Secure it. Keep the rear-edge scale visible below the strip.
2. Tape the round stop on C. Center it on the horizontal line. Record its center X, approximately 157 mm from the rear zero. The strip's square tip must approach the middle of the cylinder. If the stop could touch a corner first, realign.
3. Align the strip's rear edge at the zero tick, with the tip pointing right. Keeping it against the guide, move slowly until the first visible touch. Do not press the stop or bend the card. Read travel at the **rear edge**, to the nearest 1 mm or better. Lift and reset to zero. Repeat once.
4. Remove and re-seat the stop for setups 2 and 3. Remeasure C each time. This gives six slide readings. Keep each pair together. Each setup number groups one placement at each station.

## 3 · Run the pivot control and contact trials

1. Tape page 1 to backing card. Make small matching holes at P in the strip and board. Fit the paper fastener with its legs folded under the backing. Keep the board flat. The strip must turn freely without tilting. Check for pointer drift and measure sideways slack by gently shifting the strip without rotating it. If movement exceeds 1 mm, make a closer-fitting pivot.
2. With no stop present, check that the strip moves freely and points to 0° when aligned with the horizontal line. Read the centerline at the **tip**, extending it visually to the ticks. Each small tick is 1°. Read directly from above.
3. Place the stop at B only. Record its distance from P, approximately 145 mm. Sweep slowly from −45° to +45° and back. Mark clear, contact or uncertain. If the strip jams on the pivot or backing, correct the fixture before taking a valid reading.
4. Move the stop to A only with the arm away from it. Record A X and A Y, approximately 70 and 0 mm. From −45° turn counterclockwise toward zero. At first touch, read the **signed** angle. Back away to −45° and repeat. To approach from the other side, turn back around the unobstructed long way, keeping the stop fixed. From +45° turn clockwise toward zero twice. Keep the sign of each reading. Never force the strip through the stop.
5. Repeat B and A with two new placements each. The pivot may stay fixed. Record six readings from each direction and three B results. Photograph the overall setup and at least one contact from each direction if convenient. If a stop moves, your pivot slips or the card bends, mark the attempt invalid, retain the note and repeat that setup. Do not discard an observation simply because it differs from the others.

## 4 · Record uncertainty and return the data

Choose maximum plausible errors before looking at predictions. Use the tool's smallest graduation, alignment, repeatability and print checks. Half a division is a rounding allowance only. For a derived length obtained from two readings, include both endpoint errors. Include the effect of unequal X and Y scaling in your angular allowance. Use the larger one-sided movement at the pivot or slide guide for play. If the form's limits cannot cover your uncertainty, keep the paper record and ask for review instead of shrinking the error.

Open Record-K14.html in a browser. It is offline, does not transmit data and does not autosave. Enter the dimensions, all 18 contact readings and three B results, then download K14-readings.json. Keep the paper log. Send that file or clear photos of page 3 and the setup for analysis. Avoid personal information. The test can be reviewed even if a movement or dimension is outside the form limits.

## Optional local analysis after recording

Use CPython 3.12 with SweepGauge 0.2.0 installed. From the source root, run the following command in the activated environment. Substitute the location of the exported file and choose an unused output directory.

```powershell
python benchmarks/k14/bench.py evaluate --readings "$HOME\Downloads\K14-readings.json" --out reports/K14-session-01
```

Open `validation.md` for separate CCW, CW and travel comparisons. `validation.json` contains all 18 readings and three control results, the input hash, nominal CAD predictions, reconstructed STEP checks and per-setup residuals. Keep the copied `readings.json` private. The older `assess` command still writes `summary.txt` and `results.json`.

Residuals are observed minus predicted. The nominal reference uses the design dimensions. For each placement the script rebuilds the solids from the entered dimensions, reimports them, and extrapolates two separated OCCT gap measurements to zero. It checks the contact estimate against the analytic strip/cylinder solution to within 0.0001° or 0.0001 mm. The 0.01 mm search threshold only locates the probes. Repeatability is the absolute difference between two trials at the same placement.

The agreement test uses the as-built analytic interval. For travel the half-width is `2.5 × u + play + slide_error`. For rotation the bounds include edge and radius errors, center displacement up to `√2 × u + play`, and the angle readout allowance. These are worst-case allowances. They do not establish statistical confidence or safe travel.

| Exit | Meaning |
|---|---|
| 0 | All contacts within the propagated bounds and all controls clear. |
| 1 | A contact outside bounds or a control collision. Review the named setup and keep the original readings. |
| 2 | Input or processing error, including any calibration bar outside 99.5–100.5 mm. |
| 3 | An uncertain control with no other discrepancy. Repeat the control. |

Software cannot authenticate the origin of observations. Physical validation remains pending.
