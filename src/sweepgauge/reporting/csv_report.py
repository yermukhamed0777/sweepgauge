"""Pose and interval CSV with spreadsheet-formula escaping for text fields."""

from __future__ import annotations

import csv
from pathlib import Path

from ..analysis import Result

_DANGEROUS_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def text_safe(value: object) -> str:
    """Escape text that a spreadsheet could interpret as a formula.

    Numeric columns are never passed through this function, so legitimate
    negative numbers remain numeric.
    """
    if value is None:
        return ""
    s = str(value)
    if s.startswith(_DANGEROUS_PREFIXES):
        return "'" + s
    return s


def num(value: float | int | None) -> str:
    return "" if value is None else repr(float(value))


def write_csvs(result: Result, directory: Path) -> None:
    unit = result.config.motion.coordinate_unit
    with (directory / "poses.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(
            [
                "q",
                "q_unit",
                "pose_id",
                "geometry_state",
                "threshold_state",
                "gap_for_policy_mm",
                "raw_distance_mm",
                "common_volume_mm3",
                "volume_integration_estimate",
                "volume_unresolved",
                "inner_solution",
                "moving_witness_x_mm",
                "moving_witness_y_mm",
                "moving_witness_z_mm",
                "fixed_witness_x_mm",
                "fixed_witness_y_mm",
                "fixed_witness_z_mm",
                "numerical_allowance_mm",
                "trust_distance",
                "query_ok",
                "error_code",
                "reason",
            ]
        )
        for m in result.samples:
            wit = m.witness
            mw = wit.moving if wit else None
            fw = wit.fixed if wit else None
            w.writerow(
                [
                    num(m.q),
                    unit,
                    text_safe(m.pose_id),
                    text_safe(m.geometry_state),
                    text_safe(m.threshold_state),
                    num(m.gap_for_policy_mm),
                    num(m.raw_distance_mm),
                    num(m.common_volume_mm3),
                    num(m.volume_integration_estimate),
                    str(bool(m.volume_unresolved)),
                    "" if m.inner_solution is None else str(bool(m.inner_solution)),
                    num(mw[0] if mw else None),
                    num(mw[1] if mw else None),
                    num(mw[2] if mw else None),
                    num(fw[0] if fw else None),
                    num(fw[1] if fw else None),
                    num(fw[2] if fw else None),
                    num(result.config.checks.numerical_allowance_mm),
                    str(bool(m.trust_distance)),
                    str(bool(m.query_ok)),
                    text_safe(m.error_code),
                    text_safe(m.reason),
                ]
            )
    with (directory / "intervals.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(
            [
                "lo",
                "hi",
                "q_unit",
                "depth",
                "classification",
                "midpoint_id",
                "radius_mm",
                "displacement_mm",
                "allowance_mm",
                "lower_estimate_mm",
                "witness_ids",
                "reason",
            ]
        )
        for leaf in result.leaves:
            w.writerow(
                [
                    num(leaf.lo),
                    num(leaf.hi),
                    unit,
                    leaf.depth,
                    text_safe(leaf.classification),
                    text_safe(leaf.midpoint_id),
                    num(leaf.radius_mm),
                    num(leaf.displacement_mm),
                    num(leaf.allowance_mm),
                    num(leaf.lower_estimate_mm),
                    text_safe(",".join(leaf.witness_ids)),
                    text_safe(leaf.reason),
                ]
            )
