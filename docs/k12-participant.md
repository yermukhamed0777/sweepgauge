# Swing latch clearance exercise

Use the supplied local SweepGauge wheel, the latch STEP files, both post drawings in STEP and the three YAML files. Keep your work local. This is a simulated mechanism. No powered test is requested.

1. Record your operating system, Python version, CAD editor and start time. Install the wheel in a new Python 3.12 environment. Run `sweepgauge doctor --json`. Record any setup help you need.
2. Review the geometry in your CAD editor without moving the imported origins. The pivot is at (12, −7, 0) mm along +Z. Travel runs from −30° to +30°. The design needs 0.5 mm clearance everywhere. Write your own assessment of the original post location and the revision before running the checks.
3. From the supplied fixture folder run `sweepgauge check endpoints.yaml --out trial-endpoints`, then repeat for `check.yaml` and `revised.yaml` with different output folders. Record each exit code and open the local report.html files.
4. Explain what each outcome establishes. Pick a pose that supports your decision. Use `sweepgauge pose check.yaml --at ANGLE --out trial-pose` with your chosen angle in degrees. Inspect both exported parts in the same coordinate system. Record any disagreement and units.
5. Record total time, interruptions, confusing steps, and what you would change about the design or the tool. Would you use this on a future revision? What evidence would you need first?

Do not send private CAD, credentials or personal details. A later exercise can use a design you have permission to test locally.
