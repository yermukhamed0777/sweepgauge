# SweepGauge

Check every pair of rigid STEP solids along a synchronized mechanism path or run a single-axis study. Inspect an overlap, compare a revision in an offline 3D viewer, or export both parts at the sampled pose for CAD review.

## First run

Use CPython 3.12 on Windows x64 or Linux x86-64 with the matching native Open CASCADE dependency. Run in a new directory after installing the package.

```sh
sweepgauge doctor --json
sweepgauge example rocker --out rocker
sweepgauge view rocker/check.yaml --compare rocker/revised.yaml --frames 65 --out motion.html
sweepgauge check rocker/check.yaml --out report --json
```

Open motion.html locally. The original design deliberately fails the check with exit 1. Review report/report.html for interval evidence. Exit 0 on a check means the adaptive screen cleared under its assumptions. Exit 2 indicates an error. Exit 3 indicates unresolved intervals or sampling only. A successful viewer export only confirms file creation.

## Assembly checks

Try `sweepgauge example cell --out cell` and `sweepgauge assembly cell/check.yaml --out cell-risk`. The original five-part assembly deliberately exits 1. Open cell-risk/report.html to inspect the gate and tool. Check cell/revised.yaml with a fresh output directory to try the correction.

## Compare revisions

Run `sweepgauge compare rocker/check.yaml rocker/revised.yaml` for a Markdown table of matched poses, or add `--json` to retain exact coordinates and part hashes. The candidate must screen over the entire trajectory. An optional `--reserve-mm` value requests evidence of extra clearance beyond the configured gap.

## Manufacturing allowances and fixed-part relocation

Use `sweepgauge tolerance --help` to specify bounded material deviations, placement error and rotary indexing error. Use `sweepgauge optimize --help` to search a finite set of user-approved fixed-part shifts. The tool rechecks the selected exported geometry. Review search.html offline and check constraints outside the two-part model separately.

## Limitations

Use trusted, single-solid millimetre STEP files in a common coordinate frame. Assembly paths support fixed, rotary and sliding joints in an acyclic parent graph. The viewer samples individual poses. No physical validation or safety certification is implied. Exports can disclose sensitive geometry.

MIT licensed. The separately installed native kernel and other dependencies have their own terms.
