"""Compare two assembly manifests at matched poses.

Report changes separately from the absolute engineering state of each revision.
"""

from __future__ import annotations

import csv
import hashlib
import html
import json
import math
import tempfile
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .analysis import TOOL_VERSION
from .assembly import _pair_at, _prepare, _verify, analyze_assembly
from .errors import ConfigError, InputError, OutputError
from .mechanism import Assembly, load_assembly
from .model import sanitize
from .parallel import validate_jobs, validate_timeout

EXIT_OK = 0
EXIT_REGRESSION = 1
EXIT_INCOMPARABLE = 2
EXIT_UNRESOLVED = 3

POSITIONAL_TOLERANCE_MM = 1e-6
REVIEW_STATUSES = ("BUDGET_SHORTFALL", "UNRESOLVED")


def _semantic(model: Assembly) -> dict[str, Any]:
    """Everything that changes what a number means, not just the geometry."""
    return {
        "name": model.name,
        "checks": model.checks.normalized(),
        "sampling": {"max_depth": model.max_depth, "max_poses_per_pair": model.max_poses},
        "tolerances": {link.part.id: asdict(link.tolerance) for link in model.links},
        "path": {
            v.part.id: dict(
                parent=v.parent,
                kind=v.motion.kind if v.motion else "fixed",
                axis=v.motion.axis if v.motion else None,
                origin=v.motion.origin_mm if v.motion else None,
                values=v.values,
            )
            for v in model.links
        },
        "units": {link.part.id: link.motion.coordinate_unit if link.motion else None for link in model.links},
    }


def comparability(baseline: Assembly, candidate: Assembly) -> dict[str, Any]:
    left = _semantic(baseline)
    right = _semantic(candidate)
    reasons: list[str] = []
    if left["path"].keys() != right["path"].keys():
        reasons.append("part IDs differ")
    for part in sorted(left["path"].keys() & right["path"].keys()):
        for field, value in left["path"][part].items():
            if value != right["path"][part][field]:
                reasons.append(f"{part} joint {field} differs")
    if left["checks"] != right["checks"]:
        reasons.append(
            "check settings differ (required gap, numerical allowance, contact band, volume tolerance)"
        )
    if left["sampling"] != right["sampling"]:
        reasons.append("sampling settings differ (max depth or max poses per pair)")
    if left["tolerances"] != right["tolerances"]:
        reasons.append("per-part tolerances differ")
    if left["units"] != right["units"]:
        reasons.append("joint coordinate units differ")
    return {"comparable": not reasons, "reasons": reasons, "baseline": left, "candidate": right}


def _fmt(value: float | int | None) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, int):
        return str(value)
    return f"{float(value):.9g}"


def _pair_lookup(doc: dict[str, Any]) -> dict[tuple[str, str], dict[str, Any]]:
    return {(min(p["a"], p["b"]), max(p["a"], p["b"])): p for p in doc["pairs"]}


def _trusted(sample: dict[str, Any]) -> bool:
    return bool(
        sample["trusted"]
        and not sample["volume_unresolved"]
        and not sample["error"]
        and sample["gap_mm"] is not None
        and math.isfinite(sample["gap_mm"])
    )


def _entry(
    key: tuple[str, str],
    baseline: dict[str, Any] | None,
    candidate: dict[str, Any] | None,
    measurements: dict[tuple[str, str, float, str], dict[str, Any]],
) -> dict[str, Any]:
    a, b = key
    base = baseline
    cand = candidate
    ts: list[float] = []
    if base is not None and cand is not None and measurements:
        ts = sorted({base["critical"]["t"], cand["critical"]["t"]})
    poses: list[dict[str, Any]] = []
    for t in ts:
        poses.append(
            {
                "t": t,
                "baseline": measurements[(a, b, t, "baseline")],
                "candidate": measurements[(a, b, t, "candidate")],
            }
        )

    for pose in poses:
        x, y = pose["baseline"], pose["candidate"]
        trusted = _trusted(x) and _trusted(y)
        for field in ("gap_mm", "volume_mm3"):
            pose[field + "_delta"] = (
                y[field] - x[field] if trusted and x[field] is not None and y[field] is not None else None
            )
    if base is None:
        classification = "NEW_PAIR"
    elif cand is None:
        classification = "REMOVED_PAIR"
    elif cand["status"] == "FAIL":
        classification = (
            "REGRESSION_PERSISTS"
            if base["status"] == "FAIL"
            else "NEW_OVERLAP"
            if cand["critical"]["geometry"] == "OVERLAP"
            else "NEW_GAP_FAILURE"
        )
    elif cand["status"] in REVIEW_STATUSES:
        classification = "NEW_SHORTFALL" if cand["status"] == "BUDGET_SHORTFALL" else "INCONCLUSIVE"
    elif base["status"] == "FAIL":
        classification = "IMPROVED"
    elif base["status"] == "BUDGET_SHORTFALL":
        classification = "IMPROVED_SHORTFALL"
    elif base["status"] == "UNRESOLVED":
        classification = "INCONCLUSIVE"
    elif any(p["gap_mm_delta"] is not None and p["gap_mm_delta"] < -POSITIONAL_TOLERANCE_MM for p in poses):
        classification = "REGRESSION_GAP_DECREASE"
    else:
        classification = "NO_CHANGE"

    def _min_gap(pair: dict[str, Any] | None) -> tuple[float | None, float | None]:
        if not pair:
            return None, None
        gaps = [(s["t"], s["gap_mm"]) for s in pair.get("samples", []) if _trusted(s)]
        if not gaps:
            return None, None
        t, gap = min(gaps, key=lambda item: item[1])
        return t, gap

    base_min_t, base_min_gap = _min_gap(base)
    cand_min_t, cand_min_gap = _min_gap(cand)

    pose_deltas = [p["gap_mm_delta"] for p in poses if p["gap_mm_delta"] is not None]
    gap_delta = min(pose_deltas) if pose_deltas else None

    return {
        "a": a,
        "b": b,
        "status_baseline": base["status"] if base else None,
        "status_candidate": cand["status"] if cand else None,
        "critical_t_baseline": base["critical"]["t"] if base else None,
        "critical_t_candidate": cand["critical"]["t"] if cand else None,
        "critical_pose_shift": (
            None
            if not ts or base is None or cand is None
            else abs(cand["critical"]["t"] - base["critical"]["t"])
        ),
        "matched_poses": poses,
        "min_gap_baseline_mm": base_min_gap,
        "min_gap_baseline_t": base_min_t,
        "min_gap_candidate_mm": cand_min_gap,
        "min_gap_candidate_t": cand_min_t,
        "gap_delta_mm_min": gap_delta,
        "gap_delta_mm": gap_delta,
        "classification": classification,
        "baseline_margin_mm": base["margin_mm"] if base else None,
        "candidate_margin_mm": cand["margin_mm"] if cand else None,
        "baseline_target_mm": base["target_mm"] if base else None,
        "candidate_target_mm": cand["target_mm"] if cand else None,
        "margin_delta_mm": cand["margin_mm"] - base["margin_mm"]
        if base and cand and base["margin_mm"] is not None and cand["margin_mm"] is not None
        else None,
        "evaluations_baseline": base["evaluations"] if base else None,
        "evaluations_candidate": cand["evaluations"] if cand else None,
    }


def _measurements(
    base_model: Assembly,
    cand_model: Assembly,
    base_pairs: dict[tuple[str, str], dict[str, Any]],
    cand_pairs: dict[tuple[str, str], dict[str, Any]],
) -> dict[tuple[str, str, float, str], dict[str, Any]]:
    prepared = {"baseline": _prepare(base_model), "candidate": _prepare(cand_model)}

    def at(model: Assembly, a: str, b: str, t: float, side: str) -> dict[str, Any]:
        return _pair_at(model, a, b, t, prepared[side])

    result: dict[tuple[str, str, float, str], dict[str, Any]] = {}
    for key in sorted(set(base_pairs) | set(cand_pairs)):
        base = base_pairs.get(key)
        cand = cand_pairs.get(key)
        if base is None or cand is None:
            continue
        for t in {base["critical"]["t"], cand["critical"]["t"]}:
            result[(key[0], key[1], t, "baseline")] = at(base_model, key[0], key[1], t, "baseline")
            result[(key[0], key[1], t, "candidate")] = at(cand_model, key[0], key[1], t, "candidate")
    return result


def _verdict_label(code: int) -> str:
    if code == EXIT_OK:
        return "CLEAN comparison"
    if code == EXIT_INCOMPARABLE:
        return "NOT COMPARABLE"
    if code == EXIT_UNRESOLVED:
        return "NEEDS REVIEW"
    return "NEEDS REVIEW (regressions)"


def _html(payload: dict[str, Any]) -> str:
    esc = html.escape
    rows = []
    for p in payload["pairs"]:
        unchanged = p["classification"] == "NO_CHANGE"
        rows.append(
            f"""<tr class="{"same" if unchanged else "change"}">"""
            f"<td>{esc(p['a'])}</td><td>{esc(p['b'])}</td>"
            f"<td>{esc(p['status_baseline'] or '—')}</td>"
            f"<td>{esc(p['status_candidate'] or '—')}</td>"
            f"<td>{esc(p['classification'])}</td>"
            f"<td>{esc(_fmt(p['critical_t_baseline']))}</td>"
            f"<td>{esc(_fmt(p['critical_t_candidate']))}</td>"
            f"<td>{esc(_fmt(p['gap_delta_mm']))}</td>"
            f"<td>{esc(_fmt(p['candidate_margin_mm']))}</td>"
            "</tr>"
        )
    matched_rows = []
    for p in payload["pairs"]:
        for pose in p["matched_poses"]:
            matched_rows.append(
                "<tr>"
                f"<td>{esc(p['a'])}</td><td>{esc(p['b'])}</td>"
                f"<td>{pose['t']:g}</td>"
                f"<td>{esc(_fmt(pose['baseline']['gap_mm']))}</td>"
                f"<td>{esc(_fmt(pose['candidate']['gap_mm']))}</td>"
                f"<td>{esc(pose['baseline']['geometry'])}</td>"
                f"<td>{esc(pose['candidate']['geometry'])}</td>"
                "</tr>"
            )
    comparable = payload["comparability"]["comparable"]
    verdict = _verdict_label(payload["exit_code"])
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Assembly comparison — {esc(payload["name"])}</title>
<style>
:root {{ color-scheme: light dark; }}
body {{ font: 15px/1.5 system-ui, sans-serif; margin: 2rem auto; max-width: 90rem; padding: 0 1rem; }}
h1, h2 {{ line-height: 1.25; }}
body {{overflow-wrap:anywhere}}
#changes:checked ~ table .same {{display:none}}
a {{text-underline-offset:.2em}}
td {{font-variant-numeric:tabular-nums}}

table {{ display:block; overflow-x:auto; border-collapse: collapse; width: 100%; margin: 1rem 0 2rem; }}
th, td {{ border: 1px solid #8884; padding: .4rem .55rem; text-align: left; vertical-align: top; }}
th {{ background: #8881; }}
code {{ font-size: .9em; }}
.note {{ border-left: 4px solid #8884; padding: .5rem .8rem; margin: 1rem 0; }}
</style></head><body>
<h1>Assembly comparison</h1>
<p><a href="baseline/report.html">Baseline 3D</a> / <a href="candidate/report.html">Candidate 3D</a>
 / <a href="pairs.csv">Pairs CSV</a> / <a href="matched.csv">Matched CSV</a></p>
<p>Comparison <strong>{esc(payload["status"])}</strong>.
Requested reserve {_fmt(payload["reserve_mm"])} mm.</p>
<p>Baseline {esc(payload["baseline_status"])}<br>Candidate {esc(payload["candidate_status"])}</p>
<p>Unchanged inputs can still have interference. Review the candidate status separately.</p>
<p><strong>Verdict:</strong> {esc(verdict)} &nbsp; <strong>Exit:</strong> {payload["exit_code"]}</p>
<p>Baseline: <code>{esc(payload["baseline"])}</code><br>
Candidate: <code>{esc(payload["candidate"])}</code></p>
<div class="note"><strong>Comparable:</strong> {"yes" if comparable else "no"}<br>
{" ".join(esc(r) for r in payload["comparability"]["reasons"]) or "Conditions match."}</div>
<p>{len(payload["pairs"])} pairs · {payload["summary"]["regressions"]} regression(s) ·
{payload["summary"]["unresolved"]} needing review · {payload["summary"]["clean"]} clean.</p>
<h2>Pairs</h2>
<input id="changes" type="checkbox"><label for="changes">Hide unchanged pairs</label>
<table><thead><tr><th>A</th><th>B</th><th>Baseline</th><th>Candidate</th><th>Classification</th>
<th>Critical t (base)</th><th>Critical t (cand)</th><th>Gap Δ (worst pose)</th>
<th>Candidate reserve (mm)</th></tr></thead>
<tbody>{"".join(rows) or '<tr><td colspan="9">No pairs</td></tr>'}</tbody></table>
<h2>Matched poses</h2>
<table><thead><tr><th>A</th><th>B</th><th>t</th><th>Baseline gap (mm)</th>
<th>Candidate gap (mm)</th><th>Baseline geometry</th><th>Candidate geometry</th></tr></thead>
<tbody>{"".join(matched_rows) or '<tr><td colspan="7">No matched poses</td></tr>'}</tbody></table>
</body></html>
"""


def _write_outputs(out: Path, payload: dict[str, Any]) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "comparison.json").write_text(
        json.dumps(sanitize(payload), indent=2, ensure_ascii=True, allow_nan=False) + "\n", encoding="utf-8"
    )
    with (out / "pairs.csv").open("w", encoding="utf8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "a",
                "b",
                "status_baseline",
                "status_candidate",
                "classification",
                "critical_t_baseline",
                "critical_t_candidate",
                "critical_pose_shift",
                "gap_delta_mm",
                "baseline_margin_mm",
                "candidate_margin_mm",
                "margin_delta_mm",
                "reserve_unproven",
            ]
        )
        for p in payload["pairs"]:
            writer.writerow(
                [
                    p["a"],
                    p["b"],
                    p["status_baseline"] or "",
                    p["status_candidate"] or "",
                    p["classification"],
                    p["critical_t_baseline"],
                    p["critical_t_candidate"],
                    p["critical_pose_shift"],
                    p["gap_delta_mm"],
                ]
            )
    with (out / "matched.csv").open("w", encoding="utf8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "a",
                "b",
                "t",
                "baseline_gap_mm",
                "candidate_gap_mm",
                "baseline_geometry",
                "candidate_geometry",
                "baseline_volume_mm3",
                "candidate_volume_mm3",
            ]
        )
        for p in payload["pairs"]:
            for pose in p["matched_poses"]:
                writer.writerow(
                    [
                        p["a"],
                        p["b"],
                        pose["t"],
                        pose["baseline"]["gap_mm"],
                        pose["candidate"]["gap_mm"],
                        pose["baseline"]["geometry"],
                        pose["candidate"]["geometry"],
                        pose["baseline"]["volume_mm3"],
                        pose["candidate"]["volume_mm3"],
                    ]
                )
    (out / "summary.md").write_text(_markdown(payload), encoding="utf-8")
    (out / "report.html").write_text(_html(payload), encoding="utf-8")


def _markdown(payload: dict[str, Any]) -> str:
    lines = [
        f"# Assembly comparison — {payload['name']}",
        "",
        f"- Baseline: `{payload['baseline']}`",
        f"- Candidate: `{payload['candidate']}`",
        f"- Candidate engineering status: {payload['candidate_status']}",
        f"- Comparison: {payload['status']} / requested reserve {payload['reserve_mm']:g} mm",
        f"- Verdict: **{_verdict_label(payload['exit_code'])}** (exit {payload['exit_code']})",
        f"- Comparable: **{'yes' if payload['comparability']['comparable'] else 'no'}**",
    ]
    lines.extend(f"  - {reason}" for reason in payload["comparability"]["reasons"])
    lines += [
        "",
        f"{len(payload['pairs'])} pairs, {payload['summary']['regressions']} regression(s), "
        f"{payload['summary']['unresolved']} needing review, {payload['summary']['clean']} clean."
        if payload["status"] != "NO_CHANGE"
        else "Inputs are byte-identical; no changes.",
        "",
        "| A | B | Baseline | Candidate | Classification | Critical t (base) | Critical t (cand) | Gap Δ |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for p in payload["pairs"]:
        lines.append(
            f"| {p['a']} | {p['b']} | {p['status_baseline'] or '—'} | {p['status_candidate'] or '—'} "
            f"| {p['classification']} | {_fmt(p['critical_t_baseline'])} "
            f"| {_fmt(p['critical_t_candidate'])} | {_fmt(p['gap_delta_mm'])} |"
        )
    lines += [
        "",
        "## Matched poses",
        "",
        "| A | B | t | Base gap | Cand gap | Base geometry | Cand geometry |",
        "|---|---|---|---|---|---|---|",
    ]
    for p in payload["pairs"]:
        for pose in p["matched_poses"]:
            lines.append(
                f"| {p['a']} | {p['b']} | {pose['t']:g} | {_fmt(pose['baseline']['gap_mm'])} "
                f"| {_fmt(pose['candidate']['gap_mm'])} | {pose['baseline']['geometry']} "
                f"| {pose['candidate']['geometry']} |"
            )
    lines += [
        "",
        "## Reading this",
        "",
        "A gap delta is candidate minus baseline at the same waypoint index; negative means "
        "less clearance. `BUDGET_SHORTFALL` means the tolerance budget leaves no margin, "
        "`UNRESOLVED` means the sample could not be trusted. These are engineering reports, "
        "not physical validation.",
        "",
    ]
    return "\n".join(lines)


def compare_assemblies(
    baseline_path: str | Path,
    candidate_path: str | Path,
    out: str | Path | None = None,
    *,
    reserve_mm: float = 0.0,
    allow_incomparable: bool = False,
    jobs: int = 1,
    timeout_s: float | None = None,
    tight_bounds: bool = False,
) -> tuple[dict[str, Any], str, int]:
    """Compare two manifests, write a report, and return (payload, text, exit code)."""
    if type(reserve_mm) not in (float, int) or not math.isfinite(reserve_mm) or reserve_mm < 0:
        raise ConfigError(
            "reserve_mm must be finite and nonnegative",
            location="--reserve-mm",
            remediation="use zero for the configured clearance or specify extra millimetres",
        )
    validate_jobs(jobs)
    validate_timeout(timeout_s)
    paths = (Path(baseline_path), Path(candidate_path))
    models = (load_assembly(paths[0]), load_assembly(paths[1]))
    hashes = [hashlib.sha256(path.read_bytes()).hexdigest() for path in paths]
    if out is None:
        return _review(
            models, paths, hashes, reserve_mm, allow_incomparable, None, jobs, timeout_s, tight_bounds
        )
    dst = Path(out).absolute()
    if dst.exists() or dst.is_symlink():
        raise OutputError("output directory exists and is not empty or is already reserved")
    dst.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dst.parent) as tmp:
        stage = Path(tmp) / "review"
        stage.mkdir()
        review = _review(
            models, paths, hashes, reserve_mm, allow_incomparable, stage, jobs, timeout_s, tight_bounds
        )
        _write_outputs(stage, review[0])
        if dst.exists() or dst.is_symlink():
            raise OutputError("Comparison destination appeared during review")
        stage.rename(dst)
        return review


def _review(
    models: tuple[Assembly, Assembly],
    paths: tuple[Path, Path],
    hashes: list[str],
    reserve_mm: float,
    allow_incomparable: bool,
    stage: Path | None,
    jobs: int = 1,
    timeout_s: float | None = None,
    tight_bounds: bool = False,
) -> tuple[dict[str, Any], str, int]:
    baseline, candidate = models
    comparison = comparability(baseline, candidate)
    docs = [
        analyze_assembly(
            model,
            out=stage / name if stage else None,
            jobs=jobs,
            timeout_s=timeout_s,
            tight_bounds=tight_bounds,
        )
        for name, model in zip(("baseline", "candidate"), models, strict=True)
    ]
    left, right = map(_pair_lookup, docs)
    matchable = baseline.segments == candidate.segments and left.keys() == right.keys()
    evaluate = matchable and (comparison["comparable"] or allow_incomparable)
    measurements = _measurements(baseline, candidate, left, right) if evaluate else {}
    digests = [{v.part.id: v.part.digest for v in model.links} for model in models]
    changed = [k for k in sorted(set(digests[0]) | set(digests[1])) if digests[0].get(k) != digests[1].get(k)]
    identical = hashes[0] == hashes[1] and not changed
    pairs = [_entry(k, left.get(k), right.get(k), measurements) for k in sorted(left.keys() | right.keys())]
    for model, path, digest in zip(models, paths, hashes, strict=True):
        _verify(model)
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise InputError("Manifest changed during comparison")
    for row in pairs:
        row["transition"] = row["classification"]
        margin = row["candidate_margin_mm"]
        row["reserve_unproven"] = evaluate and reserve_mm > 0 and (margin is None or margin < reserve_mm)
        if not evaluate:
            row["classification"] = "NOT_COMPARABLE"
        elif identical and not reserve_mm:
            row["classification"] = "NO_CHANGE"
        elif row["reserve_unproven"] and margin is not None:
            row["regression_reasons"] = [
                f"screened margin {margin:.9g} mm below the {reserve_mm:g} mm reserve"
            ]
            row["classification"] = "REGRESSION_RESERVE"
        row["incomplete"] = any(
            not _trusted(pose[side]) for pose in row["matched_poses"] for side in ("baseline", "candidate")
        )
        row["contradiction"] = (
            any(
                _trusted(pose["candidate"])
                and (
                    pose["candidate"]["geometry"] == "OVERLAP"
                    or pose["candidate"]["gap_mm"] + candidate.checks.numerical_allowance_mm
                    < row["candidate_target_mm"]
                )
                for pose in row["matched_poses"]
            )
            and row["status_candidate"] == "SCREENED_UNDER_ASSUMPTIONS"
        )
    classes = {"NEW_OVERLAP", "NEW_GAP_FAILURE", "REGRESSION_PERSISTS", "REGRESSION_GAP_DECREASE"}
    reg = sum(p["classification"] in classes or p["reserve_unproven"] for p in pairs)
    unresolved = sum(
        p["status_candidate"] in REVIEW_STATUSES or p["incomplete"] or p["contradiction"]
        for p in pairs
        if p["classification"] not in classes and not p["reserve_unproven"]
    )
    if not evaluate:
        code, status = 2, "NOT_COMPARABLE"
    elif identical and not reserve_mm:
        code, status = 0, "NO_CHANGE"
    elif docs[1]["status"] == "FAIL":
        code, status = 1, "FAIL"
    elif unresolved or docs[1]["status"] in REVIEW_STATUSES or not comparison["comparable"]:
        code, status = 3, ("BUDGET_SHORTFALL" if docs[1]["status"] == "BUDGET_SHORTFALL" else "UNRESOLVED")
    elif any(p["reserve_unproven"] for p in pairs):
        code, status = 3, "RESERVE_UNPROVEN"
    elif reg:
        code, status = 1, "REGRESSION"
    else:
        code, status = 0, "SCREENED_UNDER_ASSUMPTIONS"
    counts = dict(
        clean=len(pairs) - reg - unresolved if evaluate else 0,
        regressions=reg,
        unresolved=unresolved,
        pairs=len(pairs),
        pairs_compared=sum(bool(p["matched_poses"]) for p in pairs),
    )
    payload = dict(
        schema_version=2,
        command="assembly-compare",
        name=f"{baseline.name} -> {candidate.name}",
        baseline=baseline.name,
        candidate=candidate.name,
        tool={"name": "sweepgauge", "version": TOOL_VERSION},
        kernel=docs[0]["kernel"],
        comparability=comparison,
        reserve_mm=reserve_mm,
        identical_inputs=identical,
        changed_step_ids=changed,
        manifest_sha256=hashes,
        part_sha256=digests,
        exit_code=code,
        status=status,
        baseline_status=docs[0]["status"],
        candidate_status=docs[1]["status"],
        summary=counts,
        pairs=pairs,
    )
    if code == 2:
        text = "not comparable: " + "; ".join(comparison["reasons"])
    elif status == "NO_CHANGE":
        text = f"inputs are byte-identical; no changes. Candidate: {docs[1]['status']}"
    else:
        text = f"{status} | {reg} regression(s) across {len(pairs)} pairs | candidate {docs[1]['status']}"
    return payload, text, code
