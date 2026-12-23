import runpy
from pathlib import Path

import pytest

import sweepgauge

release = runpy.run_path(str(Path(__file__).resolve().parents[2] / "scripts/release.py"))


def test_version_agrees_with_distribution():
    assert release["VERSION"] == sweepgauge.__version__


def test_sdist_manifest_covers_reviewed_resources_and_schemas():
    root = release["ROOT"]
    inventory = set((root / "release-files.txt").read_text().splitlines())
    required = {"src/sweepgauge/py.typed", "scripts/sdist_smoke.py", "scripts/wheel_smoke.py"}
    for directory in ("src/sweepgauge/resources", "schemas"):
        required.update(p.relative_to(root).as_posix() for p in (root / directory).rglob("*") if p.is_file())
    assert required <= inventory
    included = set()
    for line in (root / "MANIFEST.in").read_text().splitlines():
        if not line or line.startswith("#"):
            continue
        directive, *patterns = line.split()
        if directive == "include":
            included.update(patterns)
        elif directive == "recursive-include":
            folder, *globs = patterns
            for pattern in globs:
                included.update(p.relative_to(root).as_posix() for p in (root / folder).rglob(pattern))
    assert required <= included


@pytest.mark.parametrize("actual", [{}, {"a": b"y"}, {"a": b"x", "extra": b""}])
def test_audit_rejects_missing_altered_or_extra_files(actual):
    with pytest.raises(ValueError):
        release["compare"](actual, {"a": b"x"})


def test_private_path_filter():
    assert release["PRIVATE"].search(b"C:" + b"/Users/person/project")
    assert release["PRIVATE"].search(b"/home/" + b"person/project")
    assert not release["PRIVATE"].search(b"examples-local/rotor/check.yaml")


def test_stage_refuses_existing_destination(tmp_path):
    with pytest.raises(FileExistsError):
        release["stage"](tmp_path, {})


def test_wheel_integrity():
    contents = {"a": b"abc", "RECORD": b"a,sha256=ungWv48Bz-pBQUDeXa4iI7ADYaOWF3qctBD_YfIAFa0,3\nRECORD,,\n"}
    release["verify_record"](contents, "RECORD")
    for bad in ({"a": b"xyz"}, {"extra": b""}, {"RECORD": b"a,,\na,,\n"}):
        with pytest.raises(ValueError):
            release["verify_record"](contents | bad, "RECORD")
