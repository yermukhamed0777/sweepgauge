# Revision checks

Use `sweepgauge compare BEFORE.yaml AFTER.yaml` in a trusted working directory. Redirect stdout to a Markdown file or add `--json` to save structured evidence. The exit code gates the candidate. An expected failure of the old design can coexist with a passing revision.

```python
from sweepgauge import compare, load_config

review = compare(load_config("hinge/check.yaml"), load_config("hinge/revised.yaml"), reserve_mm=1.0)
print(review["status"], review["candidate"]["screened_margin_mm"])
```

## What gets compared

Both designs must have identical motion, sampling and checks. Export both in the same world frame. File hashes identify changes to STEP bytes, including header-only changes. A matching configuration cannot verify that the CAD author used the intended placements.

1. Run each sweep independently. Their adaptive sample coordinates may differ.
2. Select one trusted pose from each sweep. Prefer the largest observed overlap volume, then a threshold failure, then the smallest trusted gap. Ties keep the earliest coordinate. A shared coordinate produces one row.
3. Reuse exact matches and query OCCT for missing matches. At most one extra pose per design is measured outside the sweep budget. The original sweep summaries retain their original counts. The JSON flag `extra_measurement` distinguishes the additional queries.
4. Report the candidate gap minus the original policy gap at each matched coordinate. A zero policy gap does not describe penetration depth. Use the separate volume field to distinguish overlap. These selected poses cannot locate physical contact onset or every interference.
5. For a fully screened sweep, take the minimum leaf lower estimate and subtract the configured required gap. Each estimate already includes the numerical allowance and motion displacement bound. The limiting interval identifies where the estimate is tightest. An unscreened design has no screened margin.

## Decision rules

| Exit | Meaning |
|---|---|
| 0 | The candidate screened under assumptions and the estimated margin strictly exceeds the requested reserve. |
| 1 | The candidate sweep or a matched pose contains reliable failure evidence. |
| 2 | Invalid input, incompatible settings, changed STEP content during analysis or an operational error. |
| 3 | Sampling only, unresolved evidence, conflicting replay or insufficient demonstrated margin. |

The default reserve is zero. Equality returns `RESERVE_UNPROVEN`. This optional gate uses the existing partition without replanning. It cannot establish that a larger design requirement is violated. To investigate, change the required gap in both configurations and rerun. If the top-level decision conflicts with a sweep summary, use the top-level decision and inspect the replay evidence.

## CI

The packaging job runs a synthetic hinge comparison from the installed wheel. A shell step can append Markdown to `"$GITHUB_STEP_SUMMARY"`. Preserve the command exit code. Keep private geometry and detailed measurements out of shared logs. Use `check` separately for complete leaf and sample data and `pose` to inspect the coordinates reported in `poses`.
