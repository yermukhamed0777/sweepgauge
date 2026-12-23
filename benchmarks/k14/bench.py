"""K14 desktop experiment. Separate synthetic and user-recorded evidence paths."""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import math
import statistics
from pathlib import Path

from sweepgauge import __version__, analyze, load_config, write_report
from sweepgauge.errors import SweepGaugeError
from sweepgauge.geometry.occt import OcctBackend, write_synthetic_step
from sweepgauge.model import classify_measurement

HERE = Path(__file__).resolve().parent
# Labels are shared by the field sheet and the validator. Bounds define this protocol's scope.
FIELDS = {
    "scale1x": ("Sheet 1 horizontal bar", 99.5, 100.5, 100),
    "scale1y": ("Sheet 1 vertical bar", 99.5, 100.5, 100),
    "scale2x": ("Sheet 2 horizontal bar", 99.5, 100.5, 100),
    "scale2y": ("Sheet 2 vertical bar", 99.5, 100.5, 100),
    "upper": ("Axis to upper edge", 9, 11, 10),
    "lower": ("Axis to lower edge", 9, 11, 10),
    "length": ("Full strip length", 120, 124, 122),
    "reach": ("Pivot to tip", 108, 112, 110),
    "diameter": ("Stop diameter", 18, 30, 24),
    "u": ("Max error per length", 0.01, 1, 0.5),
    "play": ("Pivot motion / slide slack", 0, 1, 0.5),
    "angle_error": ("Angle reading error in degrees", 0.1, 2, 1),
    "slide_error": ("Slide reading error", 0.1, 1, 0.5),
}
SETUP = {
    "x": ("A center X from pivot", 67, 73, 70),
    "y": ("A center Y from pivot", -3, 3, 0),
    "far": ("B center distance from pivot", 142, 148, 145),
    "slide": ("C center X from rear zero", 154, 160, 157),
}
TRIALS = {
    "travel": ("Slide contact, mm", 0, 35),
    "ccw": ("From -45°, signed degrees", -45, 45),
    "cw": ("From +45°, signed degrees", -45, 45),
}
CASES = ("ccw", "cw", "travel")
CHECKS = dict(
    required_gap_mm=0.5, numerical_allowance_mm=1e-6, contact_band_mm=1e-6, volume_tolerance_mm3=1e-9
)


def nominal():
    return {k: v[3] for k, v in {**FIELDS, **SETUP}.items()}


def expected(d):
    """Ideal strip sides touch a vertical cylindrical stop. The return limits are worst-case scenarios."""
    r = d["diameter"] / 2
    x, y = d["x"], d["y"]
    radius = math.hypot(x, y)
    phi = math.degrees(math.atan2(y, x))
    u = d["u"]
    offset = math.sqrt(2) * u + d["play"]
    phase_error = math.degrees(math.asin(offset / radius))
    values = {}
    for label, edge, sign in [("ccw", "upper", -1), ("cw", "lower", 1)]:
        a = d[edge] + r
        center = phi + sign * math.degrees(math.asin(a / radius))
        deviations = [math.degrees(math.asin((a + s * 1.5 * u) / (radius - s * offset))) for s in (-1, 1)]
        bounds = sorted(phi + sign * angle for angle in deviations)
        margin = phase_error + d["angle_error"]
        values[label] = (center, bounds[0] - margin, bounds[1] + margin)
    travel = d["slide"] - r - d["length"]
    delta = 2.5 * u + d["play"] + d["slide_error"]
    values["travel"] = (travel, travel - delta, travel + delta)
    floor = d["far"] - u - d["play"] - math.hypot(d["reach"] + u, max(d["upper"], d["lower"]) + u) - r - u / 2
    return values, floor


def validate_fields(obj, fields):
    for k, (_, lo, hi, *_) in fields.items():
        val = obj.get(k)
        if type(val) not in (float, int) or not math.isfinite(val) or not lo <= val <= hi:
            raise ValueError(f"{k}: enter a finite value from {lo} to {hi}")


def validate(record):
    if not isinstance(record, dict) or set(record) != {
        "schema",
        "source",
        "specimen",
        "notes",
        "dimensions",
        "mounts",
    }:
        raise ValueError("Expected a K14 field sheet with all fields")
    if record["source"] != "physical-observations" or record["schema"] != "K14.1":
        raise ValueError("Only K14.1 field observations accepted")
    if not all(
        isinstance(record[k], str) and record[k].strip() and len(record[k]) <= 2000
        for k in ["notes", "specimen"]
    ):
        raise ValueError("Enter specimen ID and equipment notes")
    d = record["dimensions"]
    if not isinstance(d, dict) or set(d) != set(FIELDS):
        raise ValueError("Missing or extra dimensions")
    validate_fields(d, FIELDS)
    if not isinstance(record["mounts"], list) or len(record["mounts"]) != 3:
        raise ValueError("Three setups required")
    for obj in record["mounts"]:
        if not isinstance(obj, dict) or set(obj) != set(SETUP) | set(TRIALS) | {"control"}:
            raise ValueError("Incomplete setup")
        validate_fields(obj, SETUP)
        if obj["control"] not in ("clear", "contact", "uncertain"):
            raise ValueError("Record the control sweep")
        for k in TRIALS:
            if not isinstance(obj[k], list) or len(obj[k]) != 2:
                raise ValueError("Two trials per setup required")
            for v in obj[k]:
                validate_fields({k: v}, {k: TRIALS[k]})


def write_geometry(d, root):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

    root.mkdir()
    # The strip and stop overlap in Z. Their heights are illustrative. No pin or backing in the contact pair.
    arm = BRepPrimAPI_MakeBox(
        gp_Pnt(d["reach"] - d["length"], -d["lower"], 0), d["length"], d["lower"] + d["upper"], 2
    ).Shape()
    write_synthetic_step(root / "strip.step", arm)
    for name, x, y in [
        ("near", d["x"], d["y"]),
        ("far", d["far"], 0),
        ("slide", d["slide"] + d["reach"] - d["length"], 0),
    ]:
        axis = gp_Ax2(gp_Pnt(x, y, -1), gp_Dir(0, 0, 1))
        write_synthetic_step(
            root / (name + ".step"), BRepPrimAPI_MakeCylinder(axis, d["diameter"] / 2, 4).Shape()
        )
        if name == "slide":
            motion = dict(kind="prismatic", axis=[1, 0, 0], start_mm=0, end_mm=35)
        else:
            motion = dict(kind="revolute", axis=[0, 0, 1], origin_mm=[0, 0, 0], start_deg=-45, end_deg=45)
        cfg = dict(
            schema_version=1,
            name="Bench_" + name,
            units="mm",
            motion=motion,
            checks=CHECKS,
            moving=dict(id="strip", file="strip.step"),
            fixed=dict(id="stop", file=name + ".step"),
            sampling=dict(mode="uniform", intervals=70 if name == "slide" else 90, max_evaluations=100),
        )
        (root / (name + ".json")).write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf8")


def independent_gap(d, q, slide=False):
    """Inverse rotation into strip coordinates, then circle to rectangle distance."""
    t = math.radians(q)
    x = d["x"] * math.cos(t) + d["y"] * math.sin(t)
    y = -d["x"] * math.sin(t) + d["y"] * math.cos(t)
    rear = d["reach"] - d["length"]
    if slide:
        x, y = rear + d["slide"] - q, 0
    return max(
        0,
        math.hypot(max(0, rear - x, x - d["reach"]), max(0, -d["lower"] - y, y - d["upper"]))
        - d["diameter"] / 2,
    )


def exact_volume(d, q, slide=False):
    """Area clipped by four strip edges, integrated in the stop's local coordinates."""
    t = math.radians(q)
    x = d["x"] * math.cos(t) + d["y"] * math.sin(t)
    y = -d["x"] * math.sin(t) + d["y"] * math.cos(t)
    rear = d["reach"] - d["length"]
    if slide:
        x, y = rear + d["slide"] - q, 0
    r = d["diameter"] / 2
    a, b = max(-r, rear - x), min(r, d["reach"] - x)
    bottom, top = -d["lower"] - y, d["upper"] - y
    if a >= b:
        return 0.0
    knots = [a, b]
    for edge in [bottom, top]:
        if abs(edge) < r:
            z = math.sqrt(r * r - edge * edge)
            knots.extend(u for u in [-z, z] if a < u < b)

    def primitive(s):
        return 0.5 * (s * math.sqrt(max(0, r * r - s * s)) + r * r * math.asin(s / r))

    area = 0.0
    knots.sort()
    for left, right in itertools.pairwise(knots):
        h = math.sqrt(max(0, r * r - ((left + right) / 2) ** 2))
        if min(h, top) <= max(-h, bottom):
            continue
        curve = primitive(right) - primitive(left)
        area += (curve if top >= h else top * (right - left)) + (
            curve if bottom <= -h else -bottom * (right - left)
        )
    return 2 * area


def verify(d, root, full=False):
    """Cross-check true contact (not positive-clearance threshold) after STEP exchange."""
    write_geometry(d, root)
    model, control = expected(d)
    backend = OcctBackend()
    out = {"radial_lower_bound_mm": control, "contact": {}}
    for name in ("near", "slide", "far"):
        cfg = load_config(root / (name + ".json"))
        pair = backend.prepare(cfg)
        if full or name == "far":
            result = analyze(cfg)
            if full:
                write_report(result, root / (name + "-report"))
            if name == "far":
                if control <= CHECKS["required_gap_mm"] or any(
                    s.threshold_state != "ABOVE"
                    or s.error_code
                    or s.raw_distance_mm is None
                    or s.raw_distance_mm < control - 1e-6
                    for s in result.samples
                ):
                    raise ValueError("Clear control failed numerical cross-check")
                out["control_sampled_min_mm"] = result.extrema["min_sampled_reliable_gap_mm"]
                continue
            errors = []
            volume_errors = []
            retries = 0
            for s in result.samples:
                if not s.query_ok or s.error_code or s.raw_distance_mm is None:
                    raise ValueError(f"Unresolved measurement at {s.q}")
                if s.common_volume_mm3 is None:
                    raise ValueError("Missing volume")
                retries += int("VOLUME_GK_CROSSCHECK" in s.quality_flags)
                volume_errors.append(abs(s.common_volume_mm3 - exact_volume(d, s.q, name == "slide")))
                errors.append(abs(s.raw_distance_mm - independent_gap(d, s.q, name == "slide")))
            out[name + "_max_gap_error_mm"] = max(errors)
            out[name + "_max_volume_error_mm3"] = max(volume_errors)
            out[name + "_retry_count"] = retries
            if max(errors) > 1e-6 or max(volume_errors) > 1e-6:
                raise ValueError(f"{name} deviates from independent gap model")

        def gap(q, pair=pair, cfg=cfg, name=name):
            s = classify_measurement(backend.measure(pair, q, "probe"), cfg.checks)
            if s.error_code or not s.query_ok or not s.trust_distance or s.gap_for_policy_mm is None:
                raise ValueError(f"Indeterminate probe {name} at {q}")
            return s.gap_for_policy_mm

        for key, start, end in [("ccw", -45, 0), ("cw", 45, 0)] if name == "near" else [("travel", 0, 35)]:
            if gap(start) <= 0 or gap(end) > 1e-6:
                raise ValueError(f"Invalid contact bracket for {key}")
            # Approach from outside. Resolve a 0.01 mm gap instead of attempting a near-tangent Boolean.
            a, b = start, end
            for _ in range(13):
                mid = (a + b) / 2
                if gap(mid) > 0.01:
                    a = mid
                else:
                    b = mid
            # Contact must be bracketed by independent separation/overlap checks around the ideal prediction.
            center, lo, hi = model[key]
            sign = 1 if start < end else -1
            outside, inside = center - sign * 0.05, center + sign * 0.05
            before, after = gap(outside), gap(inside)
            if before <= 0.01 or after > 1e-6 or abs((a + b) / 2 - center) > 0.025:
                raise ValueError(f"Analytic and STEP contact positions disagree for {key}")
            # Extrapolate two separated OCCT probes to zero gap. The 0.01 mm bracket
            # is a numerical aid, not the predicted contact or an uncertainty bound.
            q0 = a - sign * 0.025
            g0, g1 = gap(q0), gap(a)
            if not g0 > g1 > 0:
                raise ValueError(f"Non-decreasing approach gap for {key}")
            estimate = a + (a - q0) * g1 / (g0 - g1)
            if abs(estimate - center) > 0.0001:
                raise ValueError(f"OCCT contact estimate disagrees with analytic contact for {key}")
            out["contact"][key] = dict(
                expected=center,
                occt_contact=estimate,
                occt_probes_q_gap_mm=[[q0, g0], [a, g1]],
                low=lo,
                high=hi,
                step_001_gap_bracket=[a, b],
                outside_gap_mm=before,
                inside_gap_mm=after,
            )
    return out


def assess(record, root):
    validate(record)
    rows = []
    summary = {}
    for i, m in enumerate(record["mounts"], 1):
        d = {**record["dimensions"], **{k: m[k] for k in SETUP}}
        checked = verify(d, root / f"setup-{i}")
        for key in CASES:
            values = checked["contact"][key]
            values["observed"] = m[key]
            values["residual"] = [x - values["expected"] for x in m[key]]
            values["in_range"] = [values["low"] <= x <= values["high"] for x in m[key]]
        checked["observed_control"] = m["control"]
        rows.append(checked)
    for key in CASES:
        errors = [v for row in rows for v in row["contact"][key]["residual"]]
        summary[key] = dict(
            mean_signed_error=statistics.mean(errors),
            mean_absolute_error=statistics.mean(map(abs, errors)),
            residual_sd=statistics.stdev(errors),
            max_absolute_error=max(map(abs, errors)),
            within=sum(sum(row["contact"][key]["in_range"]) for row in rows),
            n=len(errors),
        )
    if any(s["within"] < 6 for s in summary.values()) or any(
        r["observed_control"] == "contact" for r in rows
    ):
        verdict = "DISCREPANCY"
    elif any(r["observed_control"] == "uncertain" for r in rows):
        verdict = "INCONCLUSIVE"
    else:
        verdict = "CONSISTENT_WITH_ENTERED_BOUNDS"
    return dict(verdict=verdict, summary=summary, setups=rows)


def evaluate(record, root):
    """Compare both references; keep the protocol's analytic uncertainty gate."""
    doc = assess(record, root)
    doc["nominal"] = verify(nominal(), root / "nominal")
    doc["calibration_mm"] = {k: v for k, v in record["dimensions"].items() if k.startswith("scale")}
    diagnostics = []
    for i, row in enumerate(doc["setups"], 1):
        if row["observed_control"] != "clear":
            diagnostics.append(
                f"Setup {i}: control {row['observed_control']}. Check station B and pivot play."
            )
        for key, case in row["contact"].items():
            case["nominal"] = doc["nominal"]["contact"][key]["expected"]
            for model in ("nominal", "occt_contact"):
                case[model + "_residual"] = [x - case[model] for x in case["observed"]]
            a, b = case["observed"]
            case["repeat_difference"] = abs(a - b)
            for trial, ok in enumerate(case["in_range"], 1):
                if not ok:
                    diagnostics.append(f"Setup {i}: {key} trial {trial} outside the propagated bounds.")
    for key, summary in doc["summary"].items():
        cases = [row["contact"][key] for row in doc["setups"]]
        summary["unit"] = "mm" if key == "travel" else "deg"
        summary["max_repeat_difference"] = max(c["repeat_difference"] for c in cases)
        for model in ("nominal", "occt_contact"):
            residuals = [x for c in cases for x in c[model + "_residual"]]
            summary[model] = dict(
                mean_signed_error=statistics.mean(residuals),
                mean_absolute_error=statistics.mean(map(abs, residuals)),
                max_absolute_error=max(map(abs, residuals)),
            )
    doc["diagnostics"] = diagnostics
    return doc


def validation_markdown(doc):
    lines = [
        f"# K14: {doc['verdict']}",
        "",
        "18 contact readings and 3 control sweeps. Input origin is unverified. "
        "Agreement is conditional on the entered bounds and cannot establish safety.",
        "",
        "Calibration (mm): " + ", ".join(f"{k} = {v}" for k, v in doc["calibration_mm"].items()),
        "",
        "Controls (setups 1-3): " + ", ".join(r["observed_control"] for r in doc["setups"]),
        "",
        *(f"- {msg}" for msg in doc["diagnostics"] or ["All controls clear and all contacts within bounds."]),
        "",
        "Residual = observed minus predicted. OCCT contact extrapolates two positive gaps after STEP "
        "reimport. Bounds propagate the entered length, play and readout errors through the as-built "
        "analytic model. Repeat difference is the absolute difference within one placement.",
    ]
    for key, stats in doc["summary"].items():
        unit = stats["unit"]
        lines.extend(
            [
                "",
                f"## {key.upper()} ({unit})",
                "",
                f"Within bounds: {stats['within']}/6. "
                f"Max repeat difference: {stats['max_repeat_difference']:.4f}.",
                "",
                "| Reference | Mean signed | Mean absolute | Max absolute |",
                "|---|---:|---:|---:|",
            ]
        )
        for model, label in (("nominal", "Nominal CAD"), ("occt_contact", "As-built OCCT")):
            e = stats[model]
            lines.append(
                f"| {label} | {e['mean_signed_error']:.4f} | {e['mean_absolute_error']:.4f} "
                f"| {e['max_absolute_error']:.4f} |"
            )
        lines.extend(
            [
                "",
                "| Setup | Nominal | As-built OCCT | Propagated interval | Observed | Repeat difference |",
                "|---|---:|---:|---|---|---:|",
            ]
        )
        for i, row in enumerate(doc["setups"], 1):
            c = row["contact"][key]
            lines.append(
                f"| {i} | {c['nominal']:.4f} | {c['occt_contact']:.4f} "
                f"| [{c['low']:.4f}, {c['high']:.4f}] | {c['observed']} "
                f"| {c['repeat_difference']:.4f} |"
            )
    return "\n".join(lines) + "\n"


def unique(pairs):
    obj = {}
    for k, v in pairs:
        if k in obj:
            raise ValueError("Duplicate key in input")
        obj[k] = v
    return obj


def main():
    p = argparse.ArgumentParser(description="K14 local benchmark. New output folder required.")
    p.add_argument("mode", choices=["nominal", "assess", "evaluate"])
    p.add_argument("--readings", type=Path)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    if (args.mode != "nominal") != (args.readings is not None):
        p.error("assess and evaluate require --readings; nominal takes no readings")
    try:
        if args.readings:
            raw = args.readings.read_bytes()
            if len(raw) > 65536:
                raise ValueError("Oversize input")
            record = json.loads(raw, object_pairs_hook=unique)
            validate(record)
        args.out.mkdir(parents=True, exist_ok=False)
        if args.readings:
            doc = evaluate(record, args.out) if args.mode == "evaluate" else assess(record, args.out)
            doc.update(
                source="Operator-entered observations, origin not independently authenticated",
                input_sha256=hashlib.sha256(raw).hexdigest(),
                specimen=record["specimen"],
            )
            (args.out / "readings.json").write_bytes(raw)
        else:
            doc = {
                "source": "Synthetic nominal geometry only",
                "dimensions": nominal(),
                "prediction": verify(nominal(), args.out / "cad", True),
            }
        doc["sweepgauge_version"] = __version__
        if args.mode == "assess":
            report = [
                "K14 / " + doc["verdict"],
                "",
                "User-entered readings. Signed residual = observed minus predicted.",
                "Bounds use entered error allowances. Agreement does not establish safety.",
                "",
            ]
            for key in CASES:
                unit = "mm" if key == "travel" else "degrees"
                stats = doc["summary"][key]
                report.append(
                    f"{key.upper()} | {stats['within']}/6 within bounds | "
                    f"mean absolute error {stats['mean_absolute_error']:.3f} {unit}"
                )
                for i, row in enumerate(doc["setups"], 1):
                    a = row["contact"][key]
                    report.append(
                        f"  Setup {i}: model {a['expected']:.3f}, interval "
                        f"[{a['low']:.3f}, {a['high']:.3f}], observations {a['observed']}"
                    )
            report.append("Control sweeps: " + ", ".join(row["observed_control"] for row in doc["setups"]))
            (args.out / "summary.txt").write_text("\n".join(report) + "\n", encoding="utf8")
        text = json.dumps(doc, indent=2, allow_nan=False)
        if args.mode == "evaluate":
            (args.out / "validation.md").write_text(validation_markdown(doc), encoding="utf8")
            (args.out / "validation.json").write_text(text + "\n", encoding="utf8")
            print(doc["verdict"], args.out / "validation.md")
            return {"CONSISTENT_WITH_ENTERED_BOUNDS": 0, "DISCREPANCY": 1, "INCONCLUSIVE": 3}[doc["verdict"]]
        (args.out / "results.json").write_text(text + "\n", encoding="utf8")
        print(text)
    except (ValueError, OSError, TypeError, OverflowError, SweepGaugeError) as error:
        p.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
