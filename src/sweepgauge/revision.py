"""Compare two assembly manifests at matched poses.

The comparison is deliberately conservative: any part that became overlapping,
any critical gap that shrank, and any new shortfall is a regression.  Manifests
must share checks, sampling and per-part tolerances unless ``allow_incomparable``
is set, because tolerance bounds change the gap the machine can certify.
"""

from __future__ import annotations

import csv
import html
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .analysis import TOOL_VERSION
from .assembly import analyze_assembly, pair_at
from .errors import ConfigError
from .mechanism import Assembly, load_assembly
from .model import sanitize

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
        "units": {
            link.part.id: link.motion.coordinate_unit if link.motion else None for link in model.links
        },
    }


def comparability(baseline: Assembly, candidate: Assembly) -> dict[str, Any]:
    left = _semantic(baseline)
    right = _semantic(candidate)
    reasons: list[str] = []
    if left["checks"] != right["checks"]:
        reasons.append("check settings differ (required gap, numerical allowance, contact band, volume tolerance)")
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
    return {(p["a"], p["b"]): p for p in doc["pairs"]}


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
    if base is not None and cand is not None:
        ts = sorted({round(base["critical"]["t"], 9), round(cand["critical"]["t"], 9)})
    poses: list[dict[str, Any]] = []
    for t in ts:
        poses.append(
            {
                "t": t,
                "baseline": measurements[(a, b, t, "baseline")],
                "candidate": measurements[(a, b, t, "candidate")],
            }
        )

    if base is None:
        classification = "NEW_PAIR"
    elif cand is None:
        classification = "REMOVED_PAIR"
    elif cand["status"] == "FAIL" and base["status"] != "FAIL":
        classification = "NEW_OVERLAP"
    elif cand["status"] == "FAIL" and base["status"] == "FAIL":
        classification = "REGRESSION_PERSISTS"
    elif base["status"] == "FAIL" and cand["status"] != "FAIL":
        classification = "IMPROVED"
    elif cand["status"] == "BUDGET_SHORTFALL" and base["status"] != "BUDGET_SHORTFALL":
        classification = "NEW_SHORTFALL"
    elif base["status"] == "BUDGET_SHORTFALL" and cand["status"] != "BUDGET_SHORTFALL":
        classification = "IMPROVED_SHORTFALL"
    else:
        gaps = [
            (p["baseline"]["gap_mm"], p["candidate"]["gap_mm"])
            for p in poses
            if p["baseline"]["gap_mm"] is not None and p["candidate"]["gap_mm"] is not None
        ]
        if any(cand_gap < base_gap - POSITIONAL_TOLERANCE_MM for base_gap, cand_gap in gaps):
            classification = "REGRESSION_GAP_DECREASE"
        elif any(
            p["baseline"]["geometry"] == "OVERLAP" or p["candidate"]["geometry"] == "OVERLAP"
            for p in poses
        ):
            classification = "REGRESSION_APPEARED"
        elif base["status"] == cand["status"]:
            classification = "NO_CHANGE"
        else:
            classification = "CHANGED"

    def _min_gap(pair: dict[str, Any] | None) -> tuple[float | None, float | None]:
        if not pair:
            return None, None
        gaps = [(s["t"], s["gap_mm"]) for s in pair.get("samples", []) if s.get("gap_mm") is not None]
        if not gaps:
            return None, None
        t, gap = min(gaps, key=lambda item: item[1])
        return t, gap

    base_min_t, base_min_gap = _min_gap(base)
    cand_min_t, cand_min_gap = _min_gap(cand)

    pose_deltas = [
        p["candidate"]["gap_mm"] - p["baseline"]["gap_mm"]
        for p in poses
        if p["baseline"]["gap_mm"] is not None and p["candidate"]["gap_mm"] is not None
    ]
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
        "evaluations_baseline": base["evaluations"] if base else None,
        "evaluations_candidate": cand["evaluations"] if cand else None,
    }


def _measurements(
    base_model: Assembly,
    cand_model: Assembly,
    base_pairs: dict[tuple[str, str], dict[str, Any]],
    cand_pairs: dict[tuple[str, str], dict[str, Any]],
) -> dict[tuple[str, str, float, str], dict[str, Any]]:
    cache: dict[tuple[int, str, str, float, str], dict[str, Any]] = {}

    def at(model: Assembly, a: str, b: str, t: float, side: str) -> dict[str, Any]:
        key = (id(model), a, b, round(t, 9), side)
        if key not in cache:
            cache[key] = pair_at(model, a, b, t)
        return cache[key]

    result: dict[tuple[str, str, float, str], dict[str, Any]] = {}
    for key in set(base_pairs) | set(cand_pairs):
        base = base_pairs.get(key)
        cand = cand_pairs.get(key)
        if base is None or cand is None:
            continue
        for t in {round(base["critical"]["t"], 9), round(cand["critical"]["t"], 9)}:
            result[(key[0], key[1], t, "baseline")] = at(base_model, key[0], key[1], t, "baseline")
            result[(key[0], key[1], t, "candidate")] = at(cand_model, key[0], key[1], t, "candidate")
    return result


def _verdict_label(code: int) -> str:
    if code == EXIT_OK:
        return "CLEAN"
    if code == EXIT_INCOMPARABLE:
        return "NOT COMPARABLE"
    if code == EXIT_UNRESOLVED:
        return "NEEDS REVIEW (unresolved)"
    return "NEEDS REVIEW (regressions)"


def _html(payload: dict[str, Any]) -> str:
    esc = html.escape
    rows = []
    for p in payload["pairs"]:
        rows.append(
            "<tr>"
            f"<td>{esc(p['a'])}</td><td>{esc(p['b'])}</td>"
            f"<td>{esc(p['status_baseline'] or '—')}</td>"
            f"<td>{esc(p['status_candidate'] or '—')}</td>"
            f"<td>{esc(p['classification'])}</td>"
            f"<td>{esc(_fmt(p['critical_t_baseline']))}</td>"
            f"<td>{esc(_fmt(p['critical_t_candidate']))}</td>"
            f"<td>{esc(_fmt(p['gap_delta_mm']))}</td>"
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
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Assembly comparison — {esc(payload['name'])}</title>
<style>
:root {{ color-scheme: light dark; }}
body {{ font: 15px/1.5 system-ui, sans-serif; margin: 2rem auto; max-width: 90rem; padding: 0 1rem; }}
h1, h2 {{ line-height: 1.25; }}
table {{ border-collapse: collapse; width: 100%; margin: 1rem 0 2rem; }}
th, td {{ border: 1px solid #8884; padding: .4rem .55rem; text-align: left; vertical-align: top; }}
th {{ background: #8881; }}
code {{ font-size: .9em; }}
.note {{ border-left: 4px solid #8884; padding: .5rem .8rem; margin: 1rem 0; }}
</style></head><body>
<h1>Assembly comparison</h1>
<p><strong>Verdict:</strong> {esc(verdict)} &nbsp; <strong>Exit:</strong> {payload['exit_code']}</p>
<p>Baseline: <code>{esc(payload['baseline'])}</code><br>
Candidate: <code>{esc(payload['candidate'])}</code></p>
<div class="note"><strong>Comparable:</strong> {'yes' if comparable else 'no'}<br>
{' '.join(esc(r) for r in payload['comparability']['reasons']) or 'checks, sampling and per-part tolerances match.'}</div>
<p>{len(payload['pairs'])} pairs · {payload['summary']['regressions']} regression(s) ·
{payload['summary']['unresolved']} needing review · {payload['summary']['clean']} clean.</p>
<h2>Pairs</h2>
<table><thead><tr><th>A</th><th>B</th><th>Baseline</th><th>Candidate</th><th>Classification</th>
<th>Critical t (base)</th><th>Critical t (cand)</th><th>Gap Δ (worst pose)</th></tr></thead>
<tbody>{''.join(rows) or '<tr><td colspan="8">No pairs</td></tr>'}</tbody></table>
<h2>Matched poses</h2>
<table><thead><tr><th>A</th><th>B</th><th>t</th><th>Baseline gap (mm)</th>
<th>Candidate gap (mm)</th><th>Baseline geometry</th><th>Candidate geometry</th></tr></thead>
<tbody>{''.join(matched_rows) or '<tr><td colspan="7">No matched poses</td></tr>'}</tbody></table>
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
            ["a", "b", "status_baseline", "status_candidate", "classification",
             "critical_t_baseline", "critical_t_candidate", "critical_pose_shift",
             "gap_delta_mm"]
        )
        for p in payload["pairs"]:
            writer.writerow(
                [p["a"], p["b"], p["status_baseline"] or "", p["status_candidate"] or "",
                 p["classification"], p["critical_t_baseline"], p["critical_t_candidate"],
                 p["critical_pose_shift"], p["gap_delta_mm"]]
            )
    with (out / "matched.csv").open("w", encoding="utf8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["a", "b", "t", "baseline_gap_mm", "candidate_gap_mm",
                         "baseline_geometry", "candidate_geometry", "baseline_volume_mm3",
                         "candidate_volume_mm3"])
        for p in payload["pairs"]:
            for pose in p["matched_poses"]:
                writer.writerow(
                    [p["a"], p["b"], pose["t"], pose["baseline"]["gap_mm"],
                     pose["candidate"]["gap_mm"], pose["baseline"]["geometry"],
                     pose["candidate"]["geometry"], pose["baseline"]["volume_mm3"],
                     pose["candidate"]["volume_mm3"]]
                )
    (out / "summary.md").write_text(_markdown(payload), encoding="utf-8")
    (out / "report.html").write_text(_html(payload), encoding="utf-8")


def _markdown(payload: dict[str, Any]) -> str:
    lines = [
        f"# Assembly comparison — {payload['name']}",
        "",
        f"- Baseline: `{payload['baseline']}`",
        f"- Candidate: `{payload['candidate']}`",
        f"- Verdict: **{_verdict_label(payload['exit_code'])}** (exit {payload['exit_code']})",
        f"- Comparable: **{'yes' if payload['comparability']['comparable'] else 'no'}**",
    ]
    lines.extend(f"  - {reason}" for reason in payload["comparability"]["reasons"])  # type: ignore[arg-type]
    lines += [
        "",
        f"{len(payload['pairs'])} pairs, {payload['summary']['regressions']} regression(s), "
        f"{payload['summary']['unresolved']} needing review, {payload['summary']['clean']} clean."
        if not payload.get("identical_inputs") or payload.get("reserve_mm", 0) > 0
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
    lines += ["", "## Matched poses", "", "| A | B | t | Base gap | Cand gap | Base geometry | Cand geometry |",
              "|---|---|---|---|---|---|---|"]
    for p in payload["pairs"]:
        for pose in p["matched_poses"]:
            lines.append(
                f"| {p['a']} | {p['b']} | {pose['t']:g} | {_fmt(pose['baseline']['gap_mm'])} "
                f"| {_fmt(pose['candidate']['gap_mm'])} | {pose['baseline']['geometry']} "
                f"| {pose['candidate']['geometry']} |"
            )
    lines += ["", "## Reading this", "",
              "A gap delta is candidate minus baseline at the same waypoint index; negative means "
              "less clearance. `BUDGET_SHORTFALL` means the tolerance budget leaves no margin, "
              "`UNRESOLVED` means the sample could not be trusted. These are engineering reports, "
              "not physical validation.", ""]
    return "\n".join(lines)


def compare_assemblies(
    baseline_path: str | Path,
    candidate_path: str | Path,
    out: str | Path | None = None,
    *,
    reserve_mm: float = 0.0,
    allow_incomparable: bool = False,
) -> tuple[dict[str, Any], str, int]:
    """Compare two manifests, write a report, and return (payload, text, exit code)."""
    baseline = load_assembly(Path(baseline_path))
    candidate = load_assembly(Path(candidate_path))
    comparison = comparability(baseline, candidate)
    base_doc = analyze_assembly(baseline)
    cand_doc = analyze_assembly(candidate)
    base_pairs = _pair_lookup(base_doc)
    cand_pairs = _pair_lookup(cand_doc)
    measurements = _measurements(baseline, candidate, base_pairs, cand_pairs)

    keys = sorted(set(base_pairs) | set(cand_pairs))
    pairs = [
        _entry(key, base_pairs.get(key), cand_pairs.get(key), measurements)
        for key in keys
    ]

    for p in pairs:
        for pose in p["matched_poses"]:
            if pose["candidate"]["geometry"] == "OVERLAP" and pose["baseline"]["geometry"] != "OVERLAP":
                p.setdefault("regression_reasons", []).append(
                    f"overlap appears at t={pose['t']:g}"
                )

    identical_inputs = Path(baseline_path).read_bytes() == Path(candidate_path).read_bytes()
    if identical_inputs and reserve_mm <= 0:
        # Byte-identical inputs are not a revision: report the baseline state, not its failures.
        for p in pairs:
            p["classification"] = "NO_CHANGE"
            p["regression_reasons"] = []

    if reserve_mm > 0:
        for p in pairs:
            if p["status_candidate"] == "FAIL":
                continue
            gap = p.get("min_gap_candidate_mm")
            if gap is None or gap >= reserve_mm:
                continue
            t = p.get("min_gap_candidate_t")
            p.setdefault("regression_reasons", []).append(
                f"minimum candidate gap {gap:.6g} mm at t={t:g} is below the {reserve_mm:g} mm reserve"
            )
            if p["classification"] in {"NO_CHANGE", "CHANGED", "NEW_PAIR", "REMOVED_PAIR"}:
                p["classification"] = "REGRESSION_RESERVE"

    regression_classes = {
        "NEW_OVERLAP",
        "REGRESSION_PERSISTS",
        "REGRESSION_GAP_DECREASE",
        "REGRESSION_APPEARED",
        "NEW_SHORTFALL",
        "REGRESSION_RESERVE",
    }
    regressions = [p for p in pairs if p["classification"] in regression_classes]

    if not comparison["comparable"] and not allow_incomparable:
        exit_code = EXIT_INCOMPARABLE
    elif regressions:
        exit_code = EXIT_REGRESSION
    elif any(p["status_candidate"] in REVIEW_STATUSES for p in pairs if p["status_candidate"]):
        exit_code = EXIT_UNRESOLVED
    else:
        exit_code = EXIT_OK
    if identical_inputs and reserve_mm <= 0:
        exit_code = EXIT_OK

    counts = {
        "clean": sum(1 for p in pairs if p["classification"] in {"NO_CHANGE", "IMPROVED", "IMPROVED_SHORTFALL"}),
        "regressions": len(regressions),
        "unresolved": sum(
            1 for p in pairs if p["status_candidate"] in REVIEW_STATUSES and p["classification"] not in regression_classes
        ),
        "pairs": len(pairs),
        "pairs_compared": sum(1 for p in pairs if p["status_baseline"] and p["status_candidate"]),
    }
    payload = {
        "schema_version": 2,
        "command": "assembly-compare",
        "name": f"{baseline.name} -> {candidate.name}",
        "baseline": str(baseline_path),
        "candidate": str(candidate_path),
        "tool": {"name": "sweepgauge", "version": TOOL_VERSION},
        "comparability": comparison,
        "reserve_mm": reserve_mm,
        "identical_inputs": identical_inputs,
        "exit_code": exit_code,
        "summary": counts,
        "pairs": pairs,
    }
    if out is not None:
        out_path = Path(out)
        out_path.mkdir(parents=True, exist_ok=True)
        _write_outputs(out_path, payload)
    if not comparison["comparable"] and not allow_incomparable:
        text = "not comparable: " + "; ".join(comparison["reasons"])
    elif identical_inputs and reserve_mm <= 0:
        text = "inputs are byte-identical; no changes"
    elif regressions:
        text = (
            f"{len(regressions)} regression(s) across {len(pairs)} pairs; "
            f"comparable={comparison['comparable']}; report {out_path if out else 'memory'}"
        )
    elif exit_code == EXIT_UNRESOLVED:
        text = f"clean geometry but {counts['unresolved']} pair(s) need review; report written"
    else:
        text = f"clean comparison over {len(pairs)} pairs; report written"
    return payload, text, exit_code