"""Composite action adapter. Keep caller arguments separate from shell syntax."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path


def arguments(env: dict[str, str]) -> list[str]:
    command = env["SG_COMMAND"]
    if command not in ("check", "assembly", "assembly-compare", "thermal"):
        raise ValueError("Unsupported SweepGauge command")
    for field in ("SG_SUMMARY", "SG_TIGHT"):
        if env[field] not in ("true", "false"):
            raise ValueError(f"{field} must be true or false")
    paths = [env["SG_MANIFEST"]]
    options = ["--json", "--out", env["SG_OUT"]]
    if not env["SG_OUT"].strip() or any(c in env["SG_OUT"] for c in "\r\n"):
        raise ValueError("Expected a single-line output path")
    if command == "assembly-compare":
        paths.insert(0, env["SG_BASELINE"])
        if env["SG_RESERVE"]:
            options.append("--reserve-mm=" + env["SG_RESERVE"])
    elif env["SG_RESERVE"]:
        raise ValueError("reserve-mm applies only to assembly-compare")
    if any(not p.strip() for p in paths):
        raise ValueError("Provide a manifest and, for assembly-compare, a baseline")
    if env["SG_TIGHT"] == "true":
        options.append("--tight-bounds")
    return [command, *options, "--", *paths]


def main() -> int:
    env = dict(os.environ)
    code, status, out = 2, "ERROR", ""
    try:
        args = arguments(env)
        out = env["SG_OUT"]
        result = subprocess.run([sys.executable, "-I", "-m", "sweepgauge", *args], capture_output=True)
        report = json.loads(result.stdout)
        verdict = report.get("result", report)
        candidate = verdict["status"]
        if not re.fullmatch(r"[A-Z_]+", candidate) or verdict.get("exit_code", 2) != result.returncode:
            raise ValueError("Missing or inconsistent SweepGauge verdict")
        status, code = candidate, result.returncode
        if "error" in report:
            print("SweepGauge error:", json.dumps(report["error"]), file=sys.stderr)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        print(f"SweepGauge action: {error}", file=sys.stderr)
    with Path(env["GITHUB_OUTPUT"]).open("a", encoding="utf8") as stream:
        print(f"status={status}\nexit-code={code}\nreport-dir={out}", file=stream)
    summary = f"### SweepGauge: `{status}` (exit {code})\n"
    print(summary)
    if env.get("SG_SUMMARY") == "true" and env.get("GITHUB_STEP_SUMMARY"):
        with Path(env["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf8") as stream:
            print(summary, file=stream)
            if out and status != "ERROR":
                filename = {"thermal": "thermal.md", "assembly-compare": "summary.md"}.get(env["SG_COMMAND"])
                if filename and (Path(out) / filename).is_file():
                    print((Path(out) / filename).read_text(encoding="utf8"), file=stream)
    return code


if __name__ == "__main__":
    sys.exit(main())
