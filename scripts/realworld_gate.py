#!/usr/bin/env python3
"""Run the synthetic CAD clevis benchmark and enforce the CI contract.

The fixed design has a positive clearance; the original design has a genuine
interference.  The gate fails if either expectation is broken or if the fixed
design's screened margin falls below a small regression floor.
"""

from __future__ import annotations

import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
FIXED_CONFIG = ROOT / "benchmarks/realworld/cylinder_clvis_fixed/check.yaml"
OLD_CONFIG = ROOT / "benchmarks/realworld/cylinder_clvis/check.yaml"

# The fixed design's minimum screened margin is 0.008338 mm.  A 0.01 mm gate
# would reject that valid design, so keep the CI floor well below it.
MIN_SCREENED_MARGIN_MM = 0.002
MIN_OVERLAP_VOLUME_MM3 = 1.0
CRITICAL_PAIR = ("RodClevis", "Bracket")


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def run_assembly(config: Path, out: Path) -> tuple[int, dict[str, Any]]:
    """Run one assembly and return its process exit code and JSON payload."""
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "sweepgauge",
            "assembly",
            str(config),
            "--out",
            str(out),
            "--json",
        ],
        cwd=ROOT,
        text=True,
        capture_output=True,
        timeout=120,
    )
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise AssertionError(
            f"assembly {config.name} returned non-JSON stdout "
            f"(rc={proc.returncode}): {proc.stderr}\n{proc.stdout[:2000]}"
        ) from exc
    if proc.returncode not in (0, 1) or payload.get("status") == "ERROR":
        raise AssertionError(
            f"assembly {config.name} failed with rc={proc.returncode}: {payload.get('error')}"
        )
    if proc.returncode != payload.get("exit_code"):
        raise AssertionError(
            f"assembly {config.name} exit-code mismatch: "
            f"process={proc.returncode} payload={payload.get('exit_code')}"
        )
    return proc.returncode, payload


def find_pair(payload: dict[str, Any], pair: tuple[str, str]) -> dict[str, Any]:
    """Find a pair regardless of whether the tool orders A/B as given."""
    for candidate in payload["pairs"]:
        if (candidate["a"], candidate["b"]) == pair or (
            candidate["a"],
            candidate["b"],
        ) == (pair[1], pair[0]):
            return candidate
    raise AssertionError(f"pair {pair[0]}/{pair[1]} not found in a {payload['status']} result")


def check_pairs(payload: dict[str, Any]) -> None:
    expected = {
        frozenset(pair)
        for pair in (CRITICAL_PAIR, ("CylinderBody", "RodClevis"), ("CylinderBody", "Bracket"))
    }
    rows = payload["pairs"]
    require(len(rows) == payload["pair_count"] == 3, "Expected three pairs")
    require({frozenset((p["a"], p["b"])) for p in rows} == expected, "Wrong clevis pairs")
    for status, count in payload["counts"].items():
        require(count == sum(p["status"] == status for p in rows), "Pair count mismatch")
    for row in rows:
        c = row["critical"]
        require(c["trusted"] and not c["volume_unresolved"] and not c["error"], "Untrusted clevis sample")
        require(c["gap_mm"] is not None and math.isfinite(c["gap_mm"]), "Invalid distance")
        if row["status"] == "SCREENED_UNDER_ASSUMPTIONS":
            margin = row["margin_mm"]
            require(margin is not None and math.isfinite(margin) and margin > 0, "Invalid screened margin")
            end = 0.0
            for leaf in row["intervals"]:
                require(
                    leaf["lo"] == end and leaf["hi"] > end and leaf["state"] == row["status"], "Bad interval"
                )
                end = leaf["hi"]
            require(end == 1 and min(x["margin_mm"] for x in row["intervals"]) == margin, "Incomplete screen")
        else:
            require(c["volume_mm3"] is not None and math.isfinite(c["volume_mm3"]), "Invalid volume")


def check_fixed(payload: dict[str, Any]) -> float:
    check_pairs(payload)
    require(payload["exit_code"] == 0, f"fixed exit code is {payload['exit_code']}")
    require(
        payload["status"] == "SCREENED_UNDER_ASSUMPTIONS",
        f"fixed status is {payload['status']}",
    )
    counts = payload["counts"]
    require(counts["FAIL"] == 0, f"fixed FAIL count is {counts['FAIL']}")
    require(counts["UNRESOLVED"] == 0, f"fixed UNRESOLVED count is {counts['UNRESOLVED']}")
    require(
        counts["BUDGET_SHORTFALL"] == 0,
        f"fixed BUDGET_SHORTFALL count is {counts['BUDGET_SHORTFALL']}",
    )
    required_gap = payload["checks"]["required_gap_mm"]
    margins: list[float] = []
    for pair in payload["pairs"]:
        require(
            pair["status"] == "SCREENED_UNDER_ASSUMPTIONS",
            f"fixed pair {pair['a']}/{pair['b']} is {pair['status']}",
        )
        critical = pair["critical"]
        require(critical["trusted"] is True, f"{pair['a']}/{pair['b']} critical is untrusted")
        require(
            critical["volume_unresolved"] is False,
            f"{pair['a']}/{pair['b']} volume is unresolved",
        )
        require(critical["error"] is None, f"{pair['a']}/{pair['b']} has an error")
        require(
            critical["geometry"] == "SEPARATED",
            f"{pair['a']}/{pair['b']} critical geometry is {critical['geometry']}",
        )
        require(
            critical["gap_mm"] >= required_gap,
            f"{pair['a']}/{pair['b']} gap {critical['gap_mm']} < required {required_gap}",
        )
        require(pair["margin_mm"] is not None, f"{pair['a']}/{pair['b']} has no margin")
        require(
            pair["margin_mm"] >= MIN_SCREENED_MARGIN_MM,
            f"{pair['a']}/{pair['b']} margin {pair['margin_mm']} is below "
            f"the CI floor {MIN_SCREENED_MARGIN_MM}",
        )
        margins.append(pair["margin_mm"])

    critical = find_pair(payload, CRITICAL_PAIR)
    require(
        critical["status"] == "SCREENED_UNDER_ASSUMPTIONS",
        f"{CRITICAL_PAIR[0]}/{CRITICAL_PAIR[1]} is {critical['status']}",
    )
    require(
        critical["margin_mm"] >= MIN_SCREENED_MARGIN_MM,
        f"critical pair margin {critical['margin_mm']} is below the CI floor {MIN_SCREENED_MARGIN_MM}",
    )
    return min(margins)


def check_negative(payload: dict[str, Any]) -> dict[str, Any]:
    check_pairs(payload)
    require(payload["exit_code"] == 1, f"old exit code is {payload['exit_code']}")
    require(payload["status"] == "FAIL", f"old status is {payload['status']}")
    counts = payload["counts"]
    require(counts["FAIL"] == 1, f"old FAIL count is {counts['FAIL']}")
    require(
        counts["UNRESOLVED"] == 0,
        f"old UNRESOLVED count is {counts['UNRESOLVED']}",
    )
    require(
        counts["BUDGET_SHORTFALL"] == 0,
        f"old BUDGET_SHORTFALL count is {counts['BUDGET_SHORTFALL']}",
    )
    required_gap = payload["checks"]["required_gap_mm"]
    failing: list[dict[str, Any]] = []
    for pair in payload["pairs"]:
        critical = pair["critical"]
        if pair["status"] == "FAIL":
            failing.append(pair)
            require(
                critical["geometry"] == "OVERLAP",
                f"old failing pair {pair['a']}/{pair['b']} is not an overlap",
            )
            require(
                critical["volume_mm3"] >= MIN_OVERLAP_VOLUME_MM3,
                f"old failing pair {pair['a']}/{pair['b']} overlap "
                f"{critical['volume_mm3']} is below "
                f"{MIN_OVERLAP_VOLUME_MM3} mm^3",
            )
            require(
                critical["gap_mm"] <= 0.0,
                f"old failing pair {pair['a']}/{pair['b']} gap {critical['gap_mm']} is not non-positive",
            )
        else:
            require(
                pair["status"] == "SCREENED_UNDER_ASSUMPTIONS",
                f"old non-failing pair {pair['a']}/{pair['b']} is {pair['status']}",
            )
            require(
                critical["geometry"] == "SEPARATED",
                f"old non-failing pair {pair['a']}/{pair['b']} is not separated",
            )
            require(
                critical["gap_mm"] >= required_gap,
                f"old non-failing pair {pair['a']}/{pair['b']} gap "
                f"{critical['gap_mm']} < required {required_gap}",
            )
            require(
                pair["margin_mm"] is not None and pair["margin_mm"] > 0,
                f"old non-failing pair {pair['a']}/{pair['b']} has no positive margin",
            )
    require(len(failing) == 1, f"old result has {len(failing)} failing pairs")

    critical = find_pair(payload, CRITICAL_PAIR)
    require(critical["status"] == "FAIL", f"{CRITICAL_PAIR[0]}/{CRITICAL_PAIR[1]} did not fail")
    require(
        critical["critical"]["geometry"] == "OVERLAP",
        f"{CRITICAL_PAIR[0]}/{CRITICAL_PAIR[1]} critical is not an overlap",
    )
    require(
        critical["critical"]["volume_mm3"] >= MIN_OVERLAP_VOLUME_MM3,
        f"{CRITICAL_PAIR[0]}/{CRITICAL_PAIR[1]} overlap "
        f"{critical['critical']['volume_mm3']} is below "
        f"{MIN_OVERLAP_VOLUME_MM3} mm^3",
    )
    # The slot removes one half of the offset pin crescent. Integrate two
    # circular segments above the common chord through the 12 mm plate.
    r, bore, d = 4.05, 4.2, 0.30
    x = (bore**2 - r**2 - d**2) / (2 * d)

    def segment(radius: float, height: float) -> float:
        return radius**2 * math.acos(height / radius) - height * math.sqrt(radius**2 - height**2)

    expected = 6 * (segment(r, x) - segment(bore, x + d))
    require(critical["critical"]["t"] == 1, "Expected a terminal overlap")
    require(
        math.isclose(critical["critical"]["volume_mm3"], expected, abs_tol=1e-4), "Unexpected crescent volume"
    )
    return critical["critical"]


def main() -> int:
    # assembly --out requires a directory that does not exist yet, so use a
    # fresh temporary root for each case.
    with tempfile.TemporaryDirectory(prefix="sweepgauge-realworld-") as tmp:
        fixed_out = Path(tmp) / "fixed"
        negative_out = Path(tmp) / "negative"

        fixed_rc, fixed = run_assembly(FIXED_CONFIG, fixed_out)
        fixed_margin = check_fixed(fixed)

        negative_rc, negative = run_assembly(OLD_CONFIG, negative_out)
        overlap = check_negative(negative)

    print(
        f"fixed: {fixed['status']} exit={fixed_rc} "
        f"pairs={len(fixed['pairs'])} min_margin={fixed_margin:.6f} mm"
    )
    print(f"old: {negative['status']} exit={negative_rc} critical_overlap={overlap['volume_mm3']:.6f} mm^3")
    print(
        "synthetic CAD clevis gate: OK "
        f"(fixed margin floor {MIN_SCREENED_MARGIN_MM:.3f} mm; "
        f"overlap floor {MIN_OVERLAP_VOLUME_MM3:.1f} mm^3)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
