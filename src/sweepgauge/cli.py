"""Command line interface. The only layer that prints or chooses exit codes."""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NoReturn, cast

from .analysis import TOOL_VERSION, Result, analyze, write_report
from .config import load_config
from .errors import CliSyntaxError, OutputError, PoseRangeError, SweepGaugeError
from .examples import EXAMPLE_NAMES
from .model import classify_measurement, sanitize

STATUS_ERROR = "ERROR"


class JsonParser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        raise CliSyntaxError(
            message, location="command line", remediation="run with --help for valid arguments"
        )


@dataclass
class CommandOutcome:
    code: int
    payload: dict[str, Any] | list[dict[str, Any]] | None
    text: str = ""


def _parser() -> argparse.ArgumentParser:
    p = JsonParser(
        prog="sweepgauge",
        description="STEP clearance checks for single-axis pairs and multi-joint mechanisms",
    )
    p.add_argument("--json", action="store_true", help="emit one strict JSON document on stdout")
    p.add_argument("--version", action="store_true", help="print the local version")
    sub = p.add_subparsers(dest="command", parser_class=JsonParser)

    d = sub.add_parser("doctor", help="report backend availability and a minimal self-test")
    d.add_argument("--json", action="store_true", help=argparse.SUPPRESS)

    ex = sub.add_parser("example", help="create original synthetic STEP fixtures and configs")
    ex.add_argument("name", choices=EXAMPLE_NAMES)
    ex.add_argument("--out", required=True, help="new output directory")
    ex.add_argument("--json", action="store_true", help=argparse.SUPPRESS)

    imp = sub.add_parser("import-assembly", help="import a multi-solid XDE STEP assembly as fixed v2 parts")
    imp.add_argument("step_file", help="AP203/AP214/AP242 STEP file with placed solids")
    imp.add_argument("--out", required=True, help="new output directory for parts and check.yaml")
    imp.add_argument("--name", help="assembly identifier (default: input file stem)")
    imp.add_argument("--json", action="store_true", help="print the import record as JSON")

    v = sub.add_parser("validate", help="parse and validate a configuration and its two solids")
    v.add_argument("config", help="path to a YAML or JSON configuration")
    v.add_argument("--json", action="store_true", help=argparse.SUPPRESS)

    c = sub.add_parser("check", help="run the engineering clearance gate")
    c.add_argument("config", help="path to a YAML or JSON configuration")
    c.add_argument("--out", required=True, help="new output directory for the report")
    c.add_argument(
        "--tight-bounds",
        action="store_true",
        help="use planar and curved reach bounds with AABB fallback",
    )
    c.add_argument("--json", action="store_true", help=argparse.SUPPRESS)

    for command, help_text in (
        ("tolerance", "screen bounded manufacturing and placement deviations"),
        ("optimize", "search fixed-part translations and export a screened design"),
    ):
        study = sub.add_parser(command, help=help_text)
        study.add_argument("config")
        for part in ("moving", "fixed", "placement"):
            study.add_argument(
                f"--{part}-mm", type=float, required=True, help=f"maximum {part} deviation in mm"
            )
        study.add_argument(
            "--index-deg", type=float, default=0.0, help="rotary indexing error bound (default 0)"
        )
        study.add_argument("--json", action="store_true")
        if command == "tolerance":
            study.add_argument(
                "--tight-bounds",
                action="store_true",
                help="use planar and curved reach bounds with AABB fallback",
            )
        if command == "optimize":
            study.add_argument(
                "--direction",
                nargs=3,
                action="append",
                type=float,
                required=True,
                metavar=("X", "Y", "Z"),
                help="repeat for each allowed world-space direction",
            )
            study.add_argument("--step-mm", type=float, required=True)
            study.add_argument("--steps", type=int, required=True)
            study.add_argument("--out", required=True, help="new directory for the design and search record")

    solver = sub.add_parser("resolve", help="search permitted leaf relocations across all assembly pairs")
    solver.add_argument("config")
    solver.add_argument("--part", action="append", required=True, help="permitted leaf ID, repeatable")
    solver.add_argument(
        "--direction", action="append", nargs=3, type=float, required=True, help="home-frame ray, repeatable"
    )
    solver.add_argument("--steps", type=int, required=True, help="total step budget across leaves")
    solver.add_argument("--step-mm", type=float, required=True)
    solver.add_argument("--out", required=True)
    solver.add_argument("--json", action="store_true")
    assembly = sub.add_parser("assembly", help="check all pairs on a synchronized mechanism path")
    assembly.add_argument("config")
    assembly.add_argument(
        "--surface", nargs=2, metavar=("A", "B"), help="map both surfaces at the pair critical pose"
    )
    assembly.add_argument("--level", type=int, default=3, help="surface subdivision depth 0..5")
    assembly.add_argument("--jobs", type=int, default=1, help="parallel pair workers (default 1)")
    assembly.add_argument("--timeout-s", type=float, default=None, help="per-task worker timeout in seconds")
    assembly.add_argument(
        "--tight-bounds",
        action="store_true",
        help="use planar and curved reach bounds with AABB fallback",
    )
    assembly.add_argument("--out", required=True, help="new assembly report directory")
    assembly.add_argument("--json", action="store_true")
    study = sub.add_parser("simulate", help="seeded statistical assembly tolerance study")
    study.add_argument("config")
    study.add_argument("--samples", type=int, required=True)
    study.add_argument("--seed", type=int, required=True)
    study.add_argument("--jobs", type=int, default=1, help="parallel draw workers (default 1)")
    study.add_argument("--timeout-s", type=float, default=None, help="per-task worker timeout in seconds")
    study.add_argument("--out", required=True)
    study.add_argument("--json", action="store_true")
    refine = sub.add_parser("refine", help="continuously refine one leaf translation along a ray")
    refine.add_argument("config")
    refine.add_argument("--part", required=True)
    refine.add_argument("--direction", nargs=3, type=float, required=True)
    refine.add_argument("--max-mm", type=float, required=True)
    refine.add_argument("--precision-mm", type=float, required=True)
    refine.add_argument("--out", required=True)
    refine.add_argument("--json", action="store_true")

    materials = sub.add_parser("materials", help="inspect linear expansion presets without loading CAD")
    actions = materials.add_subparsers(dest="operation", required=True, parser_class=JsonParser)
    listing = actions.add_parser("list", help="list presets and their temperature windows")
    listing.add_argument("--category", choices=("alloy", "low_expansion_alloy", "ceramic", "polymer"))
    listing.add_argument("--json", action="store_true")
    show = actions.add_parser("show", help="show a preset and its engineering notes")
    show.add_argument("material_key")
    show.add_argument("--json", action="store_true")

    thermal = sub.add_parser(
        "thermal",
        help="screen a thermo-mechanical assembly across temperatures",
    )
    thermal.add_argument("config", help="path to a thermal assembly YAML or JSON manifest")
    thermal.add_argument("--out", required=True, help="new thermal report directory")
    thermal.add_argument(
        "--tight-bounds",
        action="store_true",
        help="use planar and curved reach bounds with AABB fallback",
    )
    thermal.add_argument(
        "--temperatures-c",
        default=None,
        help="comma-separated temperature override in degC, for example -20,20,160",
    )
    thermal.add_argument("--json", action="store_true")

    ac = sub.add_parser(
        "assembly-compare",
        help="compare two mechanism assemblies at matched poses and fail on regressions",
    )
    ac.add_argument("--json", action="store_true", help="print the comparison as JSON")
    ac.add_argument("baseline", help="toleranced baseline assembly YAML")
    ac.add_argument("candidate", help="toleranced candidate assembly YAML")
    ac.add_argument("--out", required=True, help="new report directory for JSON, CSV, Markdown and HTML")
    ac.add_argument(
        "--reserve-mm", type=float, default=0.0, help="extra clearance margin required above the required gap"
    )
    ac.add_argument(
        "--allow-incomparable",
        action="store_true",
        help="compare even when checks, sampling or tolerances differ",
    )
    ac.add_argument("--jobs", type=int, default=1, help="parallel pair workers per revision (default 1)")
    ac.add_argument("--timeout-s", type=float, default=None, help="per-task worker timeout in seconds")
    ac.add_argument(
        "--tight-bounds",
        action="store_true",
        help="use planar and curved reach bounds with AABB fallback",
    )

    pair = sub.add_parser("compare", help="gate a revision and measure both designs at critical poses")
    pair.add_argument("baseline")
    pair.add_argument("candidate")
    pair.add_argument(
        "--reserve-mm", type=float, default=0.0, help="extra margin to demonstrate above required gap"
    )
    pair.add_argument(
        "--json", action="store_true", help="emit machine-readable evidence instead of Markdown"
    )

    view = sub.add_parser("view", help="export measured 3D playback as a self-contained HTML file")
    view.add_argument("config", help="primary YAML or JSON config")
    view.add_argument("--compare", help="optional second config with the same motion and checks")
    view.add_argument("--frames", type=int, default=65, help="uniform measured poses (3 to 361)")
    view.add_argument("--out", required=True, help="new .html file")
    view.add_argument("--json", action="store_true", help=argparse.SUPPRESS)

    pose = sub.add_parser("pose", help="export the two parts at one absolute pose")
    pose.add_argument("config", help="path to a YAML or JSON configuration")
    pose.add_argument("--at", required=True, type=float, help="pose coordinate in the config's unit")
    pose.add_argument("--out", required=True, help="new output directory for the exported pose")
    pose.add_argument("--json", action="store_true", help=argparse.SUPPRESS)
    return p


def _subcommands(parser: argparse.ArgumentParser) -> frozenset[str]:
    """Read registered subcommand names from the parser so help and detection stay in sync."""
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction) and action.choices:
            return frozenset(action.choices)
    return frozenset()


def _flush_c_stdio() -> None:
    """Drain the C runtime on POSIX so native writes cannot leak past JSON mode."""
    if os.name == "posix":
        import ctypes

        ctypes.CDLL(None).fflush(None)


def _error_payload(exc: SweepGaugeError, command: str | None) -> dict[str, Any]:
    return cast(
        dict[str, Any],
        sanitize(
            {
                "schema_version": 1,
                "status": STATUS_ERROR,
                "command": command or "cli",
                "error": exc.to_dict(),
            }
        ),
    )


def _prepare_output(out_raw: str, sources: list[Path]) -> Path:
    out = Path(out_raw).resolve()
    if out == Path.cwd() or out == sources[0].parent.resolve():
        raise OutputError("output directory would overwrite the input directory", location=str(out))
    if any(out == src.resolve() for src in sources):
        raise OutputError("output would replace a source CAD file", location=str(out))
    if out.exists():
        if not out.is_dir() or any(out.iterdir()):
            raise OutputError(
                "output directory exists and is not empty",
                location=str(out),
                remediation="choose a new directory",
            )
        out.rmdir()
    out.parent.mkdir(parents=True, exist_ok=True)
    return out


def _doctor(args: argparse.Namespace) -> CommandOutcome:
    from .geometry.occt import available, backend_version, self_test

    avail = available()
    test = self_test() if avail else {"passed": False, "skipped": True, "reason": "backend unavailable"}
    payload = {
        "schema_version": 1,
        "tool": {"name": "sweepgauge", "version": TOOL_VERSION},
        "backend": {"distribution": "cadquery-ocp-novtk", "version": backend_version(), "available": avail},
        "self_test": test,
        "pure_api": {"load_config": True, "analyze": True, "write_report": True},
    }
    text = (
        f"sweepgauge {TOOL_VERSION} | backend "
        f"{backend_version()} ({'available' if avail else 'unavailable'}) | "
        f"self-test {'pass' if test.get('passed') else 'fail/skip'}"
    )
    return CommandOutcome(0 if avail and test.get("passed") is True else 2, payload, text)


def _example(args: argparse.Namespace) -> CommandOutcome:
    from .examples import generate_example

    out = Path(args.out).resolve()
    if out.exists() and any(out.iterdir()):
        raise OutputError(
            "output directory exists and is not empty",
            location=str(out),
            remediation="choose a new directory",
        )
    files = generate_example(args.name, out)
    payload = {
        "schema_version": 1,
        "status": "OK",
        "example": args.name,
        "out": out.name,
        "files": [p.name for p in files],
    }
    return CommandOutcome(0, payload, f"created {len(files)} files for example '{args.name}' in {out.name}")


def _validate(args: argparse.Namespace) -> CommandOutcome:
    from .geometry.occt import OcctBackend

    config = load_config(args.config)
    backend = OcctBackend()
    prepared = backend.prepare(config)
    payload = sanitize(
        {
            "schema_version": 1,
            "status": "OK",
            "config": config.normalized(),
            "inputs": {
                "moving": prepared.moving,
                "fixed": prepared.fixed,
            },
            "motion": config.motion.normalized(),
            "sweep_not_run": True,
        }
    )
    ranges = ", ".join(
        f"{k}: AABB={[round(v, 6) for v in getattr(prepared, k).aabb_mm]}" for k in ("moving", "fixed")
    )
    return CommandOutcome(0, payload, f"validated {config.name}; {ranges}")


def _check(args: argparse.Namespace) -> CommandOutcome:
    config = load_config(args.config)
    out = _prepare_output(args.out, [config.moving.path, config.fixed.path])
    result: Result = analyze(config, tight_bounds=args.tight_bounds)
    write_report(result, out)
    payload = sanitize({"schema_version": 1, **result.to_json_ready()})
    text = (
        f"{result.status} (exit {result.exit_code}) | required gap "
        f"{config.checks.required_gap_mm:g} mm | smallest sampled gap "
        f"{_fmt_num(result.extrema.get('min_sampled_reliable_gap_mm'))} mm | "
        f"unresolved leaves {result.counts['unresolved_leaves']} | "
        f"uniform unscreened {result.counts['uniform_leaves']} | "
        f"witness leaves {result.counts['witness_leaves']} | "
        f"report {out}"
    )
    return CommandOutcome(result.exit_code, payload, text)


def _fmt_num(value: Any) -> str:
    return "n/a" if value is None else f"{float(value):.9g}"


def _pose(args: argparse.Namespace) -> CommandOutcome:
    from .geometry.occt import OcctBackend, _load_part, _occt
    from .geometry.protocol import PreparedGeometry

    config = load_config(args.config)
    q = args.at
    if not math.isfinite(q) or not (config.motion.start <= q <= config.motion.end):
        raise PoseRangeError(
            f"pose {q} is outside [{config.motion.start}, {config.motion.end}] "
            f"{config.motion.coordinate_unit}",
            location="--at",
            remediation="choose a coordinate within the configured range",
        )
    out = _prepare_output(args.out, [config.moving.path, config.fixed.path])
    backend = OcctBackend()
    prepared = backend.prepare(config)
    moving_path, fixed_path = out / "moving.step", out / "fixed.step"
    backend.export_pose(prepared, q, moving_path, fixed_path)

    raw = backend.measure(prepared, q, "p0001")
    finding = classify_measurement(raw, config.checks)
    api = _occt()
    reimport_note: dict[str, Any] = {}
    try:
        import hashlib

        from .model import PartRef

        def ref(path: Path, ident: str) -> PartRef:
            return PartRef(path, ident, path.name, hashlib.sha256(path.read_bytes()).hexdigest())

        mv, mm = _load_part(ref(moving_path, config.moving.id), api)
        fx, fm = _load_part(ref(fixed_path, config.fixed.id), api)
        return_prepared = PreparedGeometry(
            radius_mm=prepared.radius_mm,
            moving=mm,
            fixed=fm,
            native={"moving": mv, "fixed": fx, "api": api, "config": config},
        )
        # The exported moving part already carries the pose in its STEP placement.
        # Measuring the reimported pair at q=0 avoids applying the transform twice.
        repeat = classify_measurement(backend.measure(return_prepared, 0.0, "p0002"), config.checks)
        d1, d2 = finding.raw_distance_mm, repeat.raw_distance_mm
        v1, v2 = finding.common_volume_mm3, repeat.common_volume_mm3
        gap_delta = None if d1 is None or d2 is None else abs(d1 - d2)
        vol_delta = None if v1 is None or v2 is None else abs(v1 - v2)
        tolerance = 1e-4
        reimport_note = {
            "performed": True,
            "gap_delta_mm": gap_delta,
            "volume_delta_mm3": vol_delta,
            "io_tolerance_mm": tolerance,
            "reproduced": (
                gap_delta is not None
                and gap_delta <= tolerance
                and vol_delta is not None
                and vol_delta <= tolerance
            ),
        }
    except Exception as exc:
        reimport_note = {
            "performed": True,
            "error": f"{type(exc).__name__}: {str(exc)[:200]}",
            "reproduced": False,
        }

    payload = sanitize(
        {
            "schema_version": 1,
            "status": "OK",
            "command": "pose",
            "config": config.normalized(),
            "at": q,
            "q_unit": config.motion.coordinate_unit,
            "finding": finding,
            "files": {"moving": moving_path.name, "fixed": fixed_path.name},
            "note": "These exports represent the sampled pose only, not a swept range.",
            "reimport_check": reimport_note,
        }
    )
    (out / "pose.json").write_text(
        json.dumps(sanitize(payload), indent=2, ensure_ascii=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    if reimport_note.get("performed") and not reimport_note.get("reproduced", False):
        return CommandOutcome(
            2, {**payload, "status": STATUS_ERROR}, "pose reimport did not reproduce the measurement"
        )
    return CommandOutcome(0, payload, f"exported pose {q:g} {config.motion.coordinate_unit} to {out.name}")


def _materials(args: argparse.Namespace) -> CommandOutcome:
    from .materials import BUILTIN_MATERIALS, resolve_material

    if args.operation == "show":
        items = [resolve_material(args.material_key)]
    else:
        items = [
            spec
            for _, spec in sorted(BUILTIN_MATERIALS.items())
            if args.category is None or spec.category == args.category
        ]
    rows = [("Key", "Name", "Category", "CTE (1e-6/K)", "+/- (1e-6/K)", "Range (degC)")]
    for spec in items:
        assert spec.valid_temp_c is not None
        lo, hi = spec.valid_temp_c
        rows.append(
            (
                spec.key,
                spec.name,
                spec.category,
                f"{spec.cte_per_k * 1e6:g}",
                f"{spec.cte_uncertainty_per_k * 1e6:g}",
                f"{lo:g} to {hi:g}",
            )
        )
    widths = [max(map(len, column)) for column in zip(*rows, strict=True)]
    lines = ["  ".join(v.ljust(w) for v, w in zip(row, widths, strict=True)).rstrip() for row in rows]
    if args.operation == "show":
        return CommandOutcome(0, items[0].to_dict(), "\n".join([*lines, items[0].notes]))
    return CommandOutcome(0, [item.to_dict() for item in items], "\n".join(lines))


def _dispatch(args: argparse.Namespace) -> CommandOutcome:
    if args.command == "materials":
        return _materials(args)
    if args.command == "doctor":
        return _doctor(args)
    if args.command == "example":
        return _example(args)
    if args.command == "import-assembly":
        from .geometry.xde import import_assembly

        report = import_assembly(Path(args.step_file), Path(args.out), name=args.name)
        return CommandOutcome(0, report, f"imported {len(report['parts'])} fixed parts into {args.out}")
    if args.command == "validate":
        return _validate(args)
    if args.command == "check":
        return _check(args)
    if args.command in ("tolerance", "optimize"):
        from .manufacturing import Tolerances, optimize, tolerance

        config = load_config(args.config)
        limits = Tolerances(args.moving_mm, args.fixed_mm, args.placement_mm, args.index_deg)
        if args.command == "tolerance":
            study = tolerance(config, limits, tight_bounds=args.tight_bounds)
            message = (
                f"{study['status']} | nominal {study['nominal']['status']} | "
                f"total deviation {study['contributions_mm']['total']:.9g} mm | "
                f"target {study['screening_target_mm']:.9g} mm | "
                f"screened margin {_fmt_num(study['remaining_margin_mm'])} mm"
            )
        else:
            study = optimize(
                config,
                limits,
                directions=args.direction,
                step_mm=args.step_mm,
                steps=args.steps,
                out=Path(args.out),
            )
            pick = study["selected"]
            message = f"{study['status']} | {len(study['trials'])} trials | {args.out}"
            if pick:
                message += (
                    f" | fixed shift {pick['shift_mm']} mm | margin {pick['remaining_margin_mm']:.9g} mm"
                )
        return CommandOutcome(study["exit_code"], study, message)
    if args.command == "simulate":
        from .mechanism import load_assembly
        from .simulation import simulate

        stats = simulate(
            load_assembly(args.config),
            samples=args.samples,
            seed=args.seed,
            out=Path(args.out),
            jobs=args.jobs,
            timeout_s=args.timeout_s,
        )
        return CommandOutcome(0, stats, f"Simulation only | {stats['counts']} | {args.out}/simulation.json")
    if args.command == "refine":
        from .resolution import refine

        result_refine = refine(
            args.config,
            part=args.part,
            direction=args.direction,
            max_mm=args.max_mm,
            precision_mm=args.precision_mm,
            out=Path(args.out),
        )
        return CommandOutcome(
            result_refine["exit_code"],
            result_refine,
            f"{result_refine['status']} | {result_refine['bracket_mm']} mm | {args.out}/search.json",
        )
    if args.command == "resolve":
        from .resolution import resolve

        solution = resolve(
            args.config,
            parts=args.part,
            directions=args.direction,
            steps=args.steps,
            step_mm=args.step_mm,
            out=Path(args.out),
        )
        return CommandOutcome(
            solution["exit_code"],
            solution,
            f"{solution['status']} | {len(solution['trials'])} trials | {args.out}/search.json",
        )
    if args.command == "assembly":
        from .assembly import analyze_assembly
        from .mechanism import load_assembly

        assembly_doc = analyze_assembly(
            load_assembly(args.config),
            out=Path(args.out),
            surface=args.surface,
            level=args.level,
            jobs=args.jobs,
            timeout_s=args.timeout_s,
            tight_bounds=args.tight_bounds,
        )
        text = (
            f"{assembly_doc['status']} | {assembly_doc['pair_count']} pairs | "
            f"{assembly_doc['counts']['FAIL']} failing | {assembly_doc['counts']['UNRESOLVED']} unresolved"
            f" | {assembly_doc['counts']['BUDGET_SHORTFALL']} shortfalls | {args.out}/report.html"
        )
        return CommandOutcome(assembly_doc["exit_code"], assembly_doc, text)
    if args.command == "thermal":
        from .thermal import _parse_temperature_override, analyze_thermal_manifest

        temperatures = (
            _parse_temperature_override(args.temperatures_c) if args.temperatures_c is not None else None
        )
        thermal_report = analyze_thermal_manifest(
            args.config,
            out_dir=Path(args.out),
            tight_bounds=args.tight_bounds,
            temperatures_c=temperatures,
        )
        worst = _fmt_num(thermal_report["worst_case_margin_mm"])
        text = (
            f"{thermal_report['status']} | {len(thermal_report['temperatures'])} temperatures | "
            f"worst-case reserve {worst} mm | {args.out}/thermal.html"
        )
        return CommandOutcome(thermal_report.exit_code, thermal_report.to_dict(), text)
    if args.command == "compare":
        from .comparison import compare, markdown

        doc = compare(load_config(args.baseline), load_config(args.candidate), reserve_mm=args.reserve_mm)
        return CommandOutcome(doc["exit_code"], doc, markdown(doc))
    if args.command == "assembly-compare":
        from .revision import compare_assemblies

        out = Path(args.out)
        doc, text, code = compare_assemblies(
            args.baseline,
            args.candidate,
            out=out,
            reserve_mm=args.reserve_mm,
            allow_incomparable=args.allow_incomparable,
            jobs=args.jobs,
            timeout_s=args.timeout_s,
            tight_bounds=args.tight_bounds,
        )
        return CommandOutcome(code, doc, text)
    if args.command == "view":
        from .viewer import write_viewer

        payload = write_viewer(
            load_config(args.config),
            Path(args.out),
            load_config(args.compare) if args.compare else None,
            args.frames,
        )
        return CommandOutcome(0, payload, f"Exported {args.frames} measured poses per case to {args.out}")
    if args.command == "pose":
        return _pose(args)
    raise CliSyntaxError("a subcommand is required", location="command line", remediation="run with --help")


def _normalize_argv(args_list: list[str]) -> list[str]:
    """Allow comma-separated negative temperature overrides after the flag."""
    normalized: list[str] = []
    index = 0
    while index < len(args_list):
        token = args_list[index]
        if (
            token == "--temperatures-c"
            and index + 1 < len(args_list)
            and args_list[index + 1].startswith("-")
            and not args_list[index + 1].startswith("--")
        ):
            normalized.append(f"--temperatures-c={args_list[index + 1]}")
            index += 2
            continue
        normalized.append(token)
        index += 1
    return normalized


def main(argv: list[str] | None = None) -> int:
    args_list = _normalize_argv(list(sys.argv[1:] if argv is None else argv))
    json_mode = "--json" in args_list
    if (
        args_list == ["--version"]
        or args_list == ["--version", "--json"]
        or args_list == ["--json", "--version"]
    ):
        payload = {"schema_version": 1, "tool": "sweepgauge", "version": TOOL_VERSION}
        if json_mode:
            print(json.dumps(payload, allow_nan=False))
        else:
            print(TOOL_VERSION)
        return 0
    commands = _subcommands(_parser())
    if "--help" in args_list or "-h" in args_list:
        if args_list[:2] in (["materials", "list"], ["materials", "show"]):
            _parser().parse_args([*args_list[:2], "--help"])
        if args_list and args_list[0] in commands:
            _parser().parse_args([args_list[0], "--help"])
        _parser().print_help()
        return 0

    command = next((token for token in args_list if token in commands), None)
    saved: int | None = None
    tmp: Any = None
    if json_mode:
        sys.stdout.flush()
        tmp = tempfile.TemporaryFile(mode="w+", encoding="utf-8")  # noqa: SIM115 - kept until stdout is restored
        saved = os.dup(1)
        os.dup2(tmp.fileno(), 1)
    try:
        try:
            args = _parser().parse_args(args_list)
            outcome = _dispatch(args)
        except SweepGaugeError as exc:
            outcome = CommandOutcome(2, _error_payload(exc, command), "")
        except Exception as exc:  # never leak a traceback by default
            wrapped = SweepGaugeError(
                f"unexpected failure: {type(exc).__name__}: {str(exc)[:200]}",
                code="INTERNAL_ERROR",
                location=command or "cli",
                remediation="inspect the report or run with a supported environment",
            )
            outcome = CommandOutcome(2, _error_payload(wrapped, command), "")
    finally:
        if saved is not None and tmp is not None:
            _flush_c_stdio()
            sys.stdout.flush()
            os.dup2(saved, 1)
            os.close(saved)
    if json_mode and tmp is not None:
        try:
            tmp.seek(0)
            native_output = tmp.read().strip()
        finally:
            tmp.close()
        document = (
            outcome.payload if outcome.payload is not None else {"schema_version": 1, "status": "ERROR"}
        )
        if native_output and isinstance(document, dict):
            document = {**document, "segregated_native_output": native_output[-2000:]}
        print(json.dumps(sanitize(document), allow_nan=False))
        return outcome.code
    if outcome.text:
        print(outcome.text, file=sys.stdout if command in ("compare", "materials") else sys.stderr)
    elif outcome.code == 2 and isinstance(outcome.payload, dict) and "error" in outcome.payload:
        error = outcome.payload["error"]
        print(error["message"], file=sys.stderr)
        if error.get("remediation"):
            print(f"Next: {error['remediation']}", file=sys.stderr)
    return outcome.code
