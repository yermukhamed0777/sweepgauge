# Contributing to SweepGauge

Use CPython 3.12. From the source root, run the following with [uv](https://docs.astral.sh/uv/) installed.

```sh
uv sync --locked --extra dev
uv run --locked --extra dev python -m sweepgauge doctor --json
uv run --locked --extra dev pytest -q
uv run --locked --extra dev ruff check src tests scripts benchmarks/k14 benchmarks/realworld benchmarks/materials
uv run --locked --extra dev ruff format --check src tests scripts benchmarks/k14 benchmarks/realworld benchmarks/materials
uv run --locked --extra dev mypy src/sweepgauge
```

Alternatively install `python -m pip install -e ".[dev]"` in an activated clean environment and run the same tools directly. Check that doctor reports a passing self-test and investigate native skips. See [release checks](docs/release-readiness.md) for archive verification.

## Changes and bug reports

- Include the OS, Python and backend versions, exact command, expected result, actual exit code and a minimal synthetic reproducer. Use the private route in [SECURITY.md](SECURITY.md) for security issues.
- For geometry changes supply an independent calculation, units, placements, allowable error and a control case. Preserve failures, unresolved intervals and uniform samples as distinct outcomes.
- Test both the command line and relevant API. Keep schema, documentation and viewer behavior aligned. For viewer work check offline use at mobile and desktop widths.
- Check fixture rights and remove private STEP headers, file paths, customer identifiers and credentials. Keep measurements and session exports outside the source tree.
- By submitting original work you agree to provide it under the [MIT license](LICENSE). Document the provenance and terms of third-party material.
- Update `release-files.txt` when public source files change. Review each addition individually.
