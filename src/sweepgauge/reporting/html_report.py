"""Standalone offline HTML review report: inline SVG, tables, no external assets."""

from __future__ import annotations

import html
import math
from pathlib import Path

from ..analysis import TOOL_VERSION, Result
from ..model import LEAF_SCREENED, LEAF_UNSCREENED_UNIFORM, Measurement

CSS = """
:root{--ink:#1b2430;--mut:#536274;--line:#c9d2dd;--bg:#fbfcfd;--ok:#1c6b3a;--bad:#9c2323;--warn:#8a5a00}
*{box-sizing:border-box}body{margin:0;color:var(--ink);background:var(--bg);font:15px/1.5 system-ui,Segoe UI,Roboto,Arial,sans-serif}
header,main{max-width:1040px;margin:0 auto;padding:1.2rem}h1{font-size:1.5rem;margin:.2rem 0}h2{font-size:1.15rem;margin-top:1.8rem;border-bottom:1px solid var(--line);padding-bottom:.3rem}
main{overflow-wrap:anywhere}table{border-collapse:collapse;width:100%;font-size:.86rem}th,td{border:1px solid var(--line);padding:.32rem .5rem;text-align:left;vertical-align:top}
th{background:#eef2f6}caption{text-align:left;font-weight:600;padding:.4rem 0}
.status{font-weight:700;padding:.3rem .7rem;border:1px solid var(--line);display:inline-block;border-radius:4px}
.ok{color:var(--ok)}.bad{color:var(--bad)}.warn{color:var(--warn)}
.finding{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:.7rem;margin:1rem 0}
.card{border:1px solid var(--line);background:#fff;padding:.7rem}.card b{display:block;font-size:1.15rem}
.assume{border-left:4px solid var(--warn);background:#fff8e8;padding:.6rem .9rem;margin:.8rem 0}
code{background:#eef2f6;padding:.1rem .3rem;overflow-wrap:anywhere}svg{width:100%;height:auto;border:1px solid var(--line);background:#fff}
.legend span{display:inline-block;margin-right:1rem;font-size:.85rem}@media(max-width:640px){header,main{padding:.7rem}table{font-size:.78rem;display:block;overflow-x:auto}.status{overflow-wrap:anywhere;max-width:100%;box-sizing:border-box}}
@media print{body{background:#fff}header,main{max-width:none}a{color:inherit}svg{max-height:60vh}table{font-size:8pt;table-layout:fixed}tr{break-inside:avoid}}
"""


def e(value: object) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _fmt(value: object) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, float):
        if not math.isfinite(value):
            return "n/a"
        return f"{value:.9g}"
    return str(value)


def _status_class(status: str) -> str:
    return "ok" if status == "SCREENED_UNDER_ASSUMPTIONS" else ("bad" if status == "FAIL" else "warn")


def _plot(result: Result, width: int = 920, height: int = 300) -> str:
    unit = result.config.motion.coordinate_unit
    g = result.config.checks.required_gap_mm
    pts = [(m.q, m.gap_for_policy_mm) for m in result.samples if m.gap_for_policy_mm is not None]
    if not pts:
        return "<p class='warn'>No valid measured gaps were available; no plot is shown.</p>"
    pad_l, pad_r, pad_t, pad_b = 62, 18, 18, 46
    xmin = min(q for q, _ in pts)
    xmax = max(q for q, _ in pts)
    if xmax <= xmin:
        xmax = xmin + 1.0
    vals = [v for _, v in pts] + [g]
    ymin = min(0.0, min(vals))
    ymax = max(vals) * 1.12 + 1e-9
    if ymax <= ymin:
        ymax = ymin + 1.0

    def X(q: float) -> float:
        return pad_l + (q - xmin) / (xmax - xmin) * (width - pad_l - pad_r)

    def Y(v: float) -> float:
        return height - pad_b - (v - ymin) / (ymax - ymin) * (height - pad_t - pad_b)

    def y_of(m: Measurement) -> float:
        value = m.gap_for_policy_mm
        assert value is not None
        return Y(value)

    out = [
        f"<svg viewBox='0 0 {width} {height}' role='img' aria-label='Measured gap versus pose with clearance threshold'>"
    ]
    out.append(
        f"<line x1='{pad_l}' y1='{height - pad_b}' x2='{width - pad_r}' y2='{height - pad_b}' stroke='#333'/>"
    )
    out.append(f"<line x1='{pad_l}' y1='{pad_t}' x2='{pad_l}' y2='{height - pad_b}' stroke='#333'/>")
    # unresolved / witness bands
    for leaf in result.leaves:
        if leaf.classification in (LEAF_SCREENED, LEAF_UNSCREENED_UNIFORM):
            continue
        x1, x2 = max(X(leaf.lo), pad_l), min(X(leaf.hi), width - pad_r)
        if x2 > x1:
            fill = "url(#hatch)" if leaf.classification == "WITNESS" else "url(#dots)"
            out.append(
                f"<rect x='{x1:.2f}' y='{pad_t}' width='{x2 - x1:.2f}' height='{height - pad_t - pad_b}' fill='{fill}' opacity='0.5'/>"
            )
    # threshold
    ty = Y(g)
    out.append(
        f"<line x1='{pad_l}' y1='{ty:.2f}' x2='{width - pad_r}' y2='{ty:.2f}' stroke='var(--bad)' stroke-dasharray='6 4'/>"
    )
    out.append(
        f"<text x='{width - pad_r - 4}' y='{ty - 5:.2f}' text-anchor='end' font-size='12' fill='var(--bad)'>required gap {_fmt(g)} mm</text>"
    )
    # measured points only, connected purely as a visual guide
    ordered = [m for m in result.samples if m.gap_for_policy_mm is not None]
    ordered.sort(key=lambda m: m.q)
    if len(ordered) > 1:
        path = " ".join(f"{'M' if i == 0 else 'L'}{X(m.q):.2f},{y_of(m):.2f}" for i, m in enumerate(ordered))
        out.append(f"<path d='{path}' fill='none' stroke='#7a8a9b' stroke-width='1'/>")
    for m in ordered:
        color = (
            "var(--bad)"
            if m.threshold_state == "BELOW"
            else ("var(--warn)" if m.threshold_state == "BORDERLINE" else "var(--ok)")
        )
        marker = "circle" if m.threshold_state == "ABOVE" else "rect"
        if marker == "circle":
            out.append(f"<circle cx='{X(m.q):.2f}' cy='{y_of(m):.2f}' r='3.4' fill='{color}'/>")
        else:
            out.append(
                f"<rect x='{X(m.q) - 3.5:.2f}' y='{y_of(m) - 3.5:.2f}' width='7' height='7' fill='{color}'/>"
            )
    out.append(f"<text x='{pad_l}' y='{height - 8}' font-size='12'>pose q ({e(unit)})</text>")
    out.append(f"<text x='{pad_l}' y='{pad_t - 4}' font-size='12'>solid gap (mm)</text>")
    out.append(
        "<defs><pattern id='hatch' width='6' height='6' patternUnits='userSpaceOnUse' patternTransform='rotate(45)'>"
        "<line x1='0' y1='0' x2='0' y2='6' stroke='#9c2323' stroke-width='2'/></pattern>"
        "<pattern id='dots' width='6' height='6' patternUnits='userSpaceOnUse'>"
        "<circle cx='2' cy='2' r='1.4' fill='#8a5a00'/></pattern></defs></svg>"
    )
    return "".join(out)


def _strip(result: Result) -> str:
    styles = {
        "SCREENED_UNDER_ASSUMPTIONS": ("#dcefe1", "S"),
        "WITNESS": ("#f2cccc", "W"),
        "UNRESOLVED": ("#f6e2b8", "U"),
        "UNSCREENED_UNIFORM": ("#dde4ec", "-"),
    }
    parts = []
    for leaf in result.leaves:
        fill, mark = styles.get(leaf.classification, ("#eee", "?"))
        parts.append(
            f"<span class='cell' title='{e(leaf.classification)} [{_fmt(leaf.lo)}, {_fmt(leaf.hi)}]' "
            f"style='background:{fill};border:1px solid var(--line);min-width:26px;display:inline-block;"
            f"text-align:center;padding:.2rem .1rem;margin:1px'>{mark}</span>"
        )
    return (
        "<p class='legend'>Interval leaves in pose order: "
        "<b>S</b> screened, <b>W</b> witness, <b>U</b> unresolved, <b>-</b> uniform unscreened.</p>"
        "<div>" + "".join(parts) + "</div>"
    )


def write_html(result: Result, path: Path) -> None:
    cfg = result.config
    unit = cfg.motion.coordinate_unit
    g = cfg.checks.required_gap_mm
    ext = result.extrema
    unresolved = result.counts["unresolved_leaves"]
    config_name = cfg.config_file.name
    pose_q = ext.get("first_violation_q")
    if pose_q is None:
        pose_q = ext.get("min_gap_q")
    command = (
        f"sweepgauge pose {config_name} --at {_fmt(pose_q)} --out reports/pose"
        if pose_q is not None
        else f"sweepgauge validate {config_name} --json"
    )
    assumptions = "".join(f"<li>{e(x)}</li>" for x in result.uncertainties)
    sample_rows = "".join(
        "<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>".format(
            e(m.pose_id),
            _fmt(m.q),
            e(m.geometry_state),
            e(m.threshold_state),
            _fmt(m.gap_for_policy_mm),
            _fmt(m.raw_distance_mm),
            _fmt(m.common_volume_mm3),
            e(m.error_code or ""),
        )
        for m in result.samples
    )
    interval_rows = "".join(
        "<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>".format(
            _fmt(l.lo),
            _fmt(l.hi),
            l.depth,
            e(l.classification),
            _fmt(l.lower_estimate_mm),
            e(l.midpoint_id or ""),
            e(l.reason or ""),
        )
        for l in result.leaves
    )
    diagnostic_rows = (
        "".join(
            f"<tr><td>{e(d.code)}</td><td>{e(d.message)}</td><td>{e(d.location or '')}</td></tr>"
            for d in result.diagnostics
        )
        or "<tr><td colspan='3'>No measurement errors recorded.</td></tr>"
    )
    fingerprint_rows = "".join(
        f"<tr><td>{e(k)}</td><td>{e(v['id'])}</td><td>{e(v['file'])}</td><td><code>{e(v['sha256'])}</code></td></tr>"
        for k, v in result.inputs.items()
        if isinstance(v, dict) and "sha256" in v
    )
    doc = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>SweepGauge report - {e(cfg.name)}</title><style>{CSS}</style></head>
<body><header><h1>SweepGauge report</h1>
<p><span class='status {_status_class(result.status)}'>{e(result.status)}</span>
 &nbsp; exit code {result.exit_code} &nbsp; case <b>{e(cfg.name)}</b> &nbsp; schema v1</p>
<p>What was checked: one moving solid against one fixed solid, both from the STEP q=0 world frame, along a
single {e(cfg.motion.kind)} axis over [{_fmt(cfg.motion.start)}, {_fmt(cfg.motion.end)}] {e(unit)}.</p></header>
<main>
<div class='finding'>
 <div class='card'>Requested gap<b>{_fmt(g)} mm</b></div>
 <div class='card'>Smallest measured gap<b>{_fmt(ext.get("min_sampled_reliable_gap_mm"))} mm</b></div>
 <div class='card'>Sampled failure coordinate<b>{_fmt(ext.get("first_violation_q"))} {e(unit)}</b></div>
 <div class='card'>Unresolved leaves<b>{unresolved}</b></div>
 <div class='card'>Witness leaves<b>{result.counts["witness_leaves"]}</b></div>
 <div class='card'>Uniform unscreened<b>{result.counts["uniform_leaves"]}</b></div>
 <div class='card'>Distinct evaluations<b>{result.counts["evaluations"]}</b></div>
</div>
<div class='assume'><b>Assumptions and uncertainty (read before the indicator)</b><ul>{assumptions}</ul>
<p>Numerical allowance {_fmt(cfg.checks.numerical_allowance_mm)} mm is an operator assumption, not a certified
kernel error. Minimum compatible allowance (mm) {e(str(result.backend.get("precision", {}).get("minimum_admissible_allowance_mm", "unavailable")))}.
A sampled failure is not the physical contact onset. Uniform sweeps never certify between-pose travel.</p></div>
<h2>Clearance versus pose</h2>
{_plot(result)}
<p class='legend'><span><span style='color:var(--ok)'>●</span> measured above threshold</span>
<span><span style='color:var(--warn)'>■</span> borderline</span>
<span><span style='color:var(--bad)'>■</span> below threshold / overlap</span>
<span>hatched: witness leaf</span><span>dotted: unresolved leaf</span>
<span>dashed line: required gap (not interpolated data)</span></p>
<table><caption>Measured poses (text equivalent of the plot)</caption><thead><tr>
<th>pose id</th><th>q ({e(unit)})</th><th>geometry</th><th>threshold</th><th>gap mm</th>
<th>raw distance mm</th><th>common volume mm&sup3;</th><th>error</th></tr></thead><tbody>{sample_rows}</tbody></table>
<h2>Interval coverage</h2>{_strip(result)}
<table><caption>Interval leaves</caption><thead><tr><th>lo</th><th>hi</th><th>depth</th><th>class</th>
<th>lower estimate mm</th><th>midpoint</th><th>reason</th></tr></thead><tbody>{interval_rows}</tbody></table>
<h2>Inputs and fingerprints</h2><table><thead><tr><th>role</th><th>id</th><th>local file</th><th>SHA-256</th></tr></thead>
<tbody>{fingerprint_rows}</tbody></table>
<h2>Reproduce a pose locally</h2><p><code>{e(command)}</code></p>
<p>The exported STEP pair represents the sampled pose only. Exports are written after this check; the source
parts are never modified. Open the two exported files in a CAD editor placed in the same world frame.</p>
<h2>Diagnostics</h2><table><thead><tr><th>code</th><th>message</th><th>location</th></tr></thead>
<tbody>{diagnostic_rows}</tbody></table>
<p>Backend: {e(result.backend.get("distribution"))} {e(result.backend.get("version"))}. Report is standalone and
requires no network. Generated by sweepgauge {e(TOOL_VERSION)}.</p>
</main></body></html>
"""
    path.write_text(doc, encoding="utf-8")
