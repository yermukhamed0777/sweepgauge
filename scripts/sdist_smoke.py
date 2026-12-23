"""Build and exercise a trusted SweepGauge source archive outside the checkout."""

import argparse
import os
import shutil
import subprocess
import tarfile
import tempfile
import venv
from pathlib import Path


def smoke(archive: Path, *, suite: bool, offline: bool) -> None:
    archive = archive.resolve(strict=True)
    if not archive.name.startswith("sweepgauge-") or not archive.name.endswith(".tar.gz"):
        raise ValueError("Expected sweepgauge-VERSION.tar.gz")
    source = Path(__file__).resolve().parents[1]
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV")}
    if offline:
        env.update(UV_OFFLINE="1", PIP_NO_INDEX="1")
    with tempfile.TemporaryDirectory(prefix="sg-sdist-") as tmp:
        root = Path(tmp).resolve()
        if root.is_relative_to(source):
            raise ValueError("Set TMPDIR to a location outside the source tree")
        venv_dir = root / "venv"
        py = venv_dir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        uv = shutil.which("uv")
        venv.create(venv_dir, with_pip=not uv)
        pip = [uv, "pip"] if uv else [py, "-I", "-m", "pip"]
        target = ["--python", py] if uv else []

        def run(*cmd, cwd=root):
            subprocess.run(cmd, cwd=cwd, env=env, check=True)

        # A unique input path forces a source build while retaining cached dependency wheels.
        local = root / archive.name
        shutil.copyfile(archive, local)
        spec = str(local) + ("[dev]" if suite else "")
        run(*pip, "install", *target, "--no-binary", "sweepgauge", spec)
        run(*pip, "check", *target)
        # Use only the tests, fixtures and smoke script that actually shipped.
        with tarfile.open(local, "r:gz") as tar:
            tar.extractall(root / "source", filter="data")
        tree = root / "source" / local.name.removesuffix(".tar.gz")
        empty = root / "smoke"
        empty.mkdir()
        run(py, "-I", tree / "scripts/wheel_smoke.py", cwd=empty)
        if suite:
            run(py, "-I", "-m", "pytest", "-q", cwd=tree)
        print(f"{archive.name}: installed source distribution passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--offline", action="store_true", help="Use cached packages and local links only")
    parser.add_argument("--suite", action="store_true", help="Also install dev extras and run shipped tests")
    args = parser.parse_args()
    smoke(args.archive, suite=args.suite, offline=args.offline)
