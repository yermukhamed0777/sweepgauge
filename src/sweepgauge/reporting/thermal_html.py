"""Standalone thermal study: render evidence on the server, select cases locally."""

import base64
import hashlib
import json
from html import escape
from importlib.resources import files
from typing import Any

from ..model import sanitize


def _num(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.8g}"


def _status(value: str) -> str:
    kind = {"SCREENED_UNDER_ASSUMPTIONS": "pass", "FAIL": "fail"}.get(value, "warn")
    return f'<span class="badge {kind}">{escape(value)}</span>'


def _rows(doc: dict[str, Any], cases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for summary, case in zip(doc["temperatures"], cases, strict=True):
        # The largest allowance can belong to a different pair than the smallest gap.
        gaps = [
            p["nominal_gap_mm"] - p["budget_mm"] for p in case["pairs"] if p["nominal_gap_mm"] is not None
        ]
        adjusted = min(gaps) if len(gaps) == len(case["pairs"]) and gaps else None
        pair = next(p for p in case["pairs"] if [p["a"], p["b"]] == case["critical"]["pair"])
        rows.append(
            {
                **summary,
                "adjusted_clearance_mm": adjusted,
                "critical_allowance_mm": pair["thermal_allowance_mm"],
                "signed_radial_gap_mm": case["critical"].get("signed_radial_gap_mm"),
            }
        )
    return rows


def _plot(rows: list[dict[str, Any]], ref: float, required: float) -> str:
    temps = [row["temperature_c"] for row in rows]
    low, high = min(ref, *temps), max(ref, *temps)
    fields = ("min_gap_mm", "adjusted_clearance_mm", "signed_radial_gap_mm")
    values: list[float] = [0.0, required, *(r[k] for r in rows for k in fields if r[k] is not None)]
    span = max(values) - min(values) or 1.0
    top, bottom = max(values) + span * 0.1, min(values) - span * 0.17

    def x(t: float) -> float:
        return 405 if high == low else 86 + 638 * (t - low) / (high - low)

    def y(v: float) -> float:
        return 38 + 226 * (top - v) / (top - bottom)

    def rule(v: float, style: str, label: str) -> str:
        return (
            f'<path class="{style}" d="M76 {y(v):.3f}H734"/>'
            f'<text x="66" y="{y(v) + 4:.3f}" text-anchor="end">{label}</text>'
        )

    parts = [
        '<svg viewBox="0 0 768 318" role="group" aria-label="Clearance versus temperature">',
        f'<rect x="76" y="{y(0):.3f}" width="658" height="{264 - y(0):.3f}" fill="#fff0ee"/>',
        "<title>Clearance (mm) by temperature (°C)</title>",
        f'<path class="reference" d="M{x(ref):.3f} 34V264"/>',
        f'<text x="{x(ref):.3f}" y="31" text-anchor="middle">Ref {_num(ref)}°</text>',
        rule(0, "zero", "0.0"),
        rule(required, "requirement", _num(required) if abs(y(required) - y(0)) > 18 else ""),
        '<text x="405" y="311" text-anchor="middle">Temperature (°C)</text>',
    ]
    for i in range(1, 5):
        level = top - (top - bottom) * i / 5
        if min(abs(y(level) - y(v)) for v in (0, required)) > 19:
            parts.append(rule(level, "grid", f"{level:.3g}"))
    for key, style in zip(fields[:2], ("nominal", "adjusted"), strict=True):
        path, move = "", "M"
        for row in rows:
            if row[key] is None:
                move = "M"
                continue
            path += f"{move}{x(row['temperature_c']):.3f} {y(row[key]):.3f}"
            move = "L"
        if path:
            parts.append(f'<path class="{style}" d="{path}"/>')
    last = -100.0
    for index, row in enumerate(rows):
        t = row["temperature_c"]
        px = x(t)
        if px - last >= 68 and (index == len(rows) - 1 or x(temps[-1]) - px >= 68):
            parts.append(f'<text x="{px:.3f}" y="284" text-anchor="middle">{_num(t)}</text>')
            last = px
        parts.append(
            f'<g class="point" data-index="{index}" tabindex="0" role="button" '
            f'aria-label="Inspect {_num(t)} degrees Celsius" transform="translate({px:.3f},0)">'
        )
        gap = row[fields[0]]
        if gap is None:
            parts.append('<text x="0" y="257" text-anchor="middle">?</text>')
        else:
            parts.append(f'<circle class="halo" cy="{y(gap):.3f}" r="13"/>')
            parts.append(f'<circle class="dot" cy="{y(gap):.3f}" r="5"/>')
        if row[fields[1]] is not None:
            parts.append(
                f'<rect x="-3" y="{y(row[fields[1]]) - 3:.3f}" width="6" height="6" fill="#08766c"/>'
            )
        if row[fields[2]] is not None:
            parts.append(
                '<path stroke="#ac2b24" stroke-width="3" '
                f'transform="translate(0,{y(row[fields[2]]):.3f})" '
                'd="M-5 -5L5 5M-5 5L5 -5"/>'
            )
        parts.append("</g>")
    return "".join(parts) + "</svg>"


def _inventory(materials: dict[str, Any]) -> str:
    entries = []
    for part, m in materials.items():
        window = m["valid_temp_c"]
        interval = " to ".join(map(_num, window)) if window else "Unspecified"
        anchor = ", ".join(map(_num, m["thermal_anchor_mm"]))
        entries.append(
            f'<tr><th scope="row">{escape(part)}</th><td>{escape(m["name"])}'
            f"<br><code>{escape(m['key'])}</code></td><td>{escape(m['category'])}</td>"
            f"<td>{_num(m['cte_per_k'] * 1e6)} ± {_num(m['cte_uncertainty_per_k'] * 1e6)}</td>"
            f"<td>{interval}</td><td>{anchor}</td><td>{escape(m['notes'])}</td></tr>"
        )
    return "".join(entries)


def render(doc: dict[str, Any], cases: list[dict[str, Any]]) -> str:
    resources = files("sweepgauge").joinpath("resources")
    css = resources.joinpath("thermal.css").read_text(encoding="utf8")
    js = resources.joinpath("thermal.js").read_text(encoding="utf8")
    digest = base64.b64encode(hashlib.sha256(js.encode()).digest()).decode()
    rows = _rows(doc, cases)
    checks = cases[0]["checks"]
    required = checks.get("min_clearance_mm", checks.get("required_gap_mm"))
    ref = doc["reference_temp_c"]
    name = escape(doc["name"])
    payload = json.dumps(
        sanitize({**doc, "temperatures": rows, "min_clearance_mm": required}),
        allow_nan=False,
        ensure_ascii=True,
        separators=(",", ":"),
    )
    payload = payload.replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")
    warnings = "".join(f'<p class="warning">{escape(w)}</p>' for w in doc["thermal_warnings"])
    body = "".join(
        f'<tr data-index="{i}"><th scope="row"><button>{_num(r["temperature_c"])} °C</button></th>'
        f"<td>{_status(r['status'])}</td><td>{_num(r['min_gap_mm'])}</td>"
        f"<td>{_num(r['adjusted_clearance_mm'])}</td><td>{_num(r['worst_case_margin_mm'])}</td>"
        f"<td>{_num(r['max_overlap_mm3'])}</td><td>{_num(r['signed_radial_gap_mm'])}</td></tr>"
        for i, r in enumerate(rows)
    )
    overlap = max(r["max_overlap_mm3"] for r in rows)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; base-uri 'none';
style-src 'unsafe-inline'; script-src 'sha256-{digest}'">
<title>{name} · Thermal clearance | SweepGauge</title><style>{css}</style></head>
<body><main><header><div class="brand">SWEEPGAUGE <span>/</span> THERMAL STUDY</div>
<div class="title"><h1>{name}</h1>{_status(doc["status"])}</div>
<p class="range"><span>{_num(rows[0]["temperature_c"])} to {_num(rows[-1]["temperature_c"])} °C</span>
<span>Reference {_num(ref)} °C</span><span>Uncertainty ±{_num(doc["temperature_uncertainty_c"])} °C</span></p>
<div class="metrics"><div>Minimum nominal gap<b>{_num(doc["min_gap_mm"])} mm</b></div>
<div>Worst-case margin<b>{_num(doc["worst_case_margin_mm"])} mm</b></div>
<div>Maximum overlap<b>{_num(overlap)} mm³</b></div></div></header>
{warnings}<section class="study"><div><h2>Clearance (mm) vs. temperature</h2>
<div class="legend"><span>● Nominal gap</span><span>■ After allowances</span>
<span>┄ Required {_num(required)} mm</span><span>0.0 mm · Contact</span></div>
<div class="scroll chart">{_plot(rows, ref, required)}</div>
<p>Choose a point or temperature row. Lines connect tested cases only. Red shading marks negative clearance.
An allowance deficit alone does not prove interference. A red cross marks cylinder radial interference.</p>
</div><aside aria-live="polite"><small>SELECTED CASE</small><h2 id="temperature"></h2>
<div id="verdict"></div><dl id="inspector"></dl>
<noscript>Enable JavaScript to select cases.</noscript></aside>
</section><section><h2>Temperature cases</h2><div class="scroll"><table><thead><tr><th>Temperature</th>
<th>Verdict</th><th>Gap (mm)</th><th>Adjusted (mm)</th><th>Margin (mm)</th><th>Overlap (mm³)</th>
<th>Signed radial (mm)</th></tr></thead><tbody id="cases">{body}</tbody></table></div>
<p>Adjusted clearance is the minimum sampled pair gap after its additive manufacturing and thermal budget.
Screened margins also deduct required clearance, motion and numerical allowances. Failures show witnessed
deficits. Solid gap is unsigned. Signed radial gaps apply only to overlapping parallel cylinders.</p>
</section><section><h2>Materials &amp; expansion</h2><div class="scroll"><table><thead><tr><th>Part</th>
<th>Material</th><th>Category</th><th>&alpha; ± &delta;&alpha; (10⁻⁶ K⁻¹)</th>
<th>Window (°C)</th><th>Anchor (mm)</th>
<th>Engineering notes</th></tr></thead><tbody>{_inventory(doc["materials"])}</tbody></table></div></section>
<footer><h2>Engineering assumptions</h2>Isothermal free expansion of each component.
Coupled joint-mount shift: <b>{"on" if doc["couple_joint_mounts"] else "off"}</b>.
Sampled poses and bounded motion intervals apply only at the listed temperatures. CTE uncertainty is
first order. Thermal gradients, thermo-elastic bowing and stress FEA are outside scope.
<p>SweepGauge {escape(doc["tool"]["version"])} · {doc["total_evaluations"]} evaluations</p></footer>
</main><script id="thermal-data" type="application/json">{payload}</script>
<script>{js}</script></body></html>"""
