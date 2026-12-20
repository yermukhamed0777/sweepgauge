"""Offline fixed-part relocation study. No input names or executable content."""

from html import escape
from typing import Any


def _number(value: float | None) -> str:
    return "—" if value is None else f"{value:.8g}"


def _vector(values: list[float]) -> str:
    return " / ".join(_number(v) for v in values)


def render_search(report: dict[str, Any]) -> str:
    source = report["original"]
    pick = report["selected"]
    trials = report["trials"]
    target = source["screening_target_mm"]
    stack = source["contributions_mm"]
    total = stack["total"]
    cards = [
        ("Required gap", source["original_gap_mm"]),
        ("Tolerance stack", total),
        ("Screening target", target),
        ("Screened margin", pick["remaining_margin_mm"] if pick else None),
    ]
    stats = "".join(
        f"<div>{label}<strong>{_number(value)} <small>mm</small></strong></div>" for label, value in cards
    )
    bars = ""
    for key, title in (
        ("moving", "Moving part"),
        ("fixed", "Fixed part"),
        ("placement", "Placement"),
        ("index", "Rotary indexing"),
    ):
        percent = 100 * (stack[key] / total) if total else 0
        bars += f'<div class="row">{title}<span><i style="width:{percent:.5f}%"></i></span>'
        bars += f"<b>{_number(stack[key])} mm</b></div>"
    rows = ""
    for t in trials:
        winner = bool(pick and pick["shift_mm"] == t["shift_mm"])
        label = "Selected" if winner else escape(t["status"].replace("_", " ").lower())
        rows += '<tr class="win">' if winner else "<tr>"
        rows += f"<td>{_number(t['distance_mm'])}</td><td>{_vector(t['shift_mm'])}</td>"
        rows += f"<td>{_number(t['expanded_target']['min_sampled_gap_mm'])}</td>"
        rows += f"<td>{_number(t['remaining_margin_mm'])}</td><td>{label}</td></tr>"
    heading = "No screened candidate"
    note = "Only the specified grid was searched. Review the individual trials before changing the search."
    link = ""
    if pick:
        heading = (
            "Keep the original placement"
            if not pick["distance_mm"]
            else (f"Move the fixed part {_number(pick['distance_mm'])} mm")
        )
        note = f"World shift X / Y / Z in mm &nbsp; <b>{_vector(pick['shift_mm'])}</b>"
        link = '<a href="evidence/report.html">Open interval evidence →</a>'
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'">
<title>SweepGauge | Fixed part study</title>
<style>
*{{box-sizing:border-box}}body{{background:#f3f6f7;color:#142f43;margin:0;font:15px/1.55 system-ui,sans-serif}}
main{{max-width:1030px;margin:auto;padding:3vw}}header,section{{padding:clamp(15px,3vw,32px);border-radius:14px}}
header{{background:#112f41;color:white}}header small,a{{color:#74ead5;font-weight:bold;letter-spacing:.06em}}
h1{{font-size:clamp(25px,4vw,40px);line-height:1.2;margin:.45em 0}}h2{{margin:0 0 1em;font-size:20px}}
section{{background:white;margin:16px 0}}.stats{{display:grid;grid-template-columns:repeat(4,1fr);gap:16px}}
strong{{display:block;font-size:22px;overflow-wrap:anywhere}}strong small{{font-size:13px}}
.row{{display:grid;grid-template-columns:1fr 3fr 1fr;gap:10px;align-items:center;margin:10px 0}}
span,i{{display:block;height:10px;border-radius:5px;background:#ebf1f3}}i{{background:#087b70}}
b{{text-align:right;overflow-wrap:anywhere}}.scroll{{overflow:auto}}table{{width:100%;border-collapse:collapse}}
th,td{{text-align:right;padding:10px;border-bottom:1px solid #dde7ea;font-variant-numeric:tabular-nums}}
td{{white-space:nowrap}}th:last-child,td:last-child{{text-align:left}}.win{{background:#d3f8ed;color:#035e51}}
@media(max-width:680px){{.stats{{grid-template-columns:1fr 1fr}}.row{{grid-template-columns:1fr 1fr 1fr}}}}
@media print{{.scroll{{overflow:visible}}td,th{{white-space:normal;font-size:10px}}header,a{{color:#142f43}}}}
</style><main><header><small>SWEEPGAUGE &nbsp; / &nbsp; FIXED PART STUDY</small>
<h1>{heading}</h1><p>{note}</p>{link}</header><section class="stats">{stats}</section>
<section><h2>Worst-case displacement budget</h2>{bars}
<p>The solver applies the numerical allowance of {_number(source["numerical_allowance_mm"])} mm separately.</p>
</section><section><h2>Search history · {len(trials)} trials</h2>
<div class="scroll"><table><thead><tr><th>Shift (mm)</th><th>X / Y / Z (mm)</th>
<th>Sampled min (mm)</th><th>Margin (mm)</th><th>Decision</th></tr></thead><tbody>{rows}</tbody></table></div>
<p>Margin uses the weakest interval lower estimate minus the screening target.
A dash means no margin was established. Budget shortfall alone does not prove physical interference.</p>
<p>Only two rigid parts were checked. Verify available mounting space, adjacent parts and function
before changing a design. Results depend on the supplied bounds.</p></section></main></html>"""
