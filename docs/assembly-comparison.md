# Assembly revision comparison

Compare two [v2 assembly manifests](assemblies.md) in place. The [synthetic CAD clevis](../benchmarks/realworld/README.md) example runs from the source directory.

```sh
python -m sweepgauge assembly-compare benchmarks/realworld/cylinder_clvis/check.yaml benchmarks/realworld/cylinder_clvis_fixed/check.yaml --reserve-mm 0.002 --out review --json
```

Use a new output directory. Open `report.html` and follow the links to the individual baseline and candidate 3D reviews. These show their own representative poses. `pairs.csv` lists each unordered pair once. `matched.csv` gives measurements from both revisions at each distinct critical coordinate from either side. `summary.md` is suitable for a private CI log. `comparison.json` includes the STEP digests, statuses, reserve checks and matched pose records. Reports include potentially sensitive geometry. Run the native parser only on trusted files.

`--tight-bounds` enables exact polyhedral vertices and [curved reach enclosures](mathematics.md) with an AABB fallback in both sweeps. It is off by default and does not alter matched-pose measurements. Python callers can pass `compare_assemblies(..., tight_bounds=True)`.

`--jobs` (1 to 64, default 1) checks pairs of each revision in spawned worker processes when set above 1. `--jobs 1` runs in-process unless `--timeout-s` is supplied, which forces a spawned worker per revision so timeouts remain killable. `--timeout-s` bounds the parent wait per worker result; a broken or timed-out worker fails closed with `WORKER_FAILED` or `WORKER_TIMEOUT`. Matched-pose measurements run in the parent after both revision sweeps.

```python
from pathlib import Path
from sweepgauge import compare_assemblies

root = Path("benchmarks/realworld")
review, message, code = compare_assemblies(
    root / "cylinder_clvis/check.yaml",
    root / "cylinder_clvis_fixed/check.yaml",
    reserve_mm=0.002,
)
print(code, review["candidate_status"], message)
```

## How to read the decision

This is a change detector. **For absolute clearance acceptance require candidate_status = SCREENED_UNDER_ASSUMPTIONS as well as comparison exit 0.** Identical manifest bytes and all matching STEP digests without a reserve request produce NO_CHANGE even when an unchanged design fails. Run `assembly` separately for a standalone clearance gate.

| Exit | Interpretation |
| --- | --- |
| 0 | No change or candidate screened without a detected regression |
| 1 | Candidate nominal failure or a matched gap decrease exceeding 0.000001 mm on otherwise screened pairs |
| 2 | Invalid input, incompatible models or execution error |
| 3 | Unresolved evidence, tolerance shortfall or requested reserve unproven |

Part IDs and parent chains, joint axes, origins, values, units, checks, sampling and tolerances must agree. Names, file paths and part order may change. Use `--allow-incomparable` only for diagnosis at the same waypoint indices. Changed paths can put the bodies at different physical poses. Mismatched ID sets or segment counts cannot be overridden. A diagnostic comparison with mismatched settings cannot pass.

The minimum gap delta is the smallest candidate minus baseline difference at the matched coordinates. Missing or untrusted evidence leaves a blank delta. Zero gap can mean contact or penetration. Inspect the separate overlap volumes. Screened reserve is the minimum interval lower bound less the expanded target including manufacturing allowances. Each side uses its own geometry. A positive `--reserve-mm` requires at least that much reserve on every candidate pair, using unrounded values. A missing reserve cannot pass. With the supplied corrected clevis, a 0.01 mm floor produces exit 3 even though the nominal gap at alignment is 0.15 mm.

To publish a summary in an existing trusted GitHub Actions job, install the package first and use this Bash step. Keep review files local for confidential assemblies.

```yaml
- name: Check design change
  shell: bash
  run: |
    rc=0
    python -m sweepgauge assembly-compare baseline/check.yaml proposed/check.yaml --out review --reserve-mm 0.002 || rc=$?
    if test -f review/summary.md; then cat review/summary.md >> "$GITHUB_STEP_SUMMARY"; fi
    exit "$rc"
```

The evidence applies to the specified synchronized path under the supplied assumptions. It does not establish contact onset or physical performance.
