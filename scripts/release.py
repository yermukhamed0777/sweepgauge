"""Stage reviewed files or compare built distributions against the source inventory."""

import argparse
import base64
import csv
import hashlib
import io
import re
import tarfile
import tomllib
import zipfile
from email.parser import BytesParser
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
PROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text("utf8"))["project"]
VERSION = PROJECT["version"]
STEM = f"sweepgauge-{VERSION}"
SOURCE = f"sweepgauge-{VERSION}"
PRIVATE = re.compile(
    rb"(?i)(?:[a-z]:[\\/]+users[\\/]+|/home/[a-z0-9_.-]+/|/root/\.cache/|-----BEGIN \w+ PRIVATE KEY|"
    rb"github_pat_[a-z0-9_]{30,}|gh[pousr]_[a-z0-9]{30,}|AKIA[A-Z0-9]{16})"
)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def inventory():
    files = {}
    for name in (ROOT / "release-files.txt").read_text("utf8").splitlines():
        path = ROOT / name
        require(path.resolve().is_relative_to(ROOT) and path.is_file(), name)
        require(path.relative_to(ROOT).as_posix() == name and name not in files, name)
        require(path.resolve() == path and not path.is_symlink(), name)
        data = path.read_bytes()
        require(not PRIVATE.search(data), f"Inspect sensitive content in {name}")
        files[name] = data
    for name, data in files.items():
        if name.endswith(".md"):
            for link in re.findall(r"\]\(([^ )]+)", data.decode("utf8")):
                if link.startswith(("https://", "http://", "#")):
                    continue
                target = ((ROOT / name).parent / link.split("#")[0]).resolve().relative_to(ROOT)
                require(target.as_posix() in files, f"{name} links to missing {link}")
    return files


def stage(out, files):
    out.mkdir(parents=True, exist_ok=False)
    with zipfile.ZipFile(out / f"{SOURCE}.zip", "x") as archive:
        for name, data in sorted(files.items()):
            entry = zipfile.ZipInfo(f"{SOURCE}/{name}")
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, data, compress_type=zipfile.ZIP_DEFLATED)
    print("Staged", len(files), "reviewed source files")


def compare(actual, expected):
    require(actual.keys() == expected.keys(), f"Inventory mismatch {actual.keys() ^ expected.keys()}")
    for name, data in actual.items():
        require(data == expected[name], f"Different contents in {name}")


def verify_record(contents, record):
    """Validate the wheel's manifest, including its own unhashed entry."""
    rows = list(csv.reader(io.StringIO(contents[record].decode("utf8"))))
    require(len(rows) == len(contents) and {row[0] for row in rows} == contents.keys(), "RECORD inventory")
    for name, digest, size in rows:
        if name == record:
            require(not digest and not size, "RECORD self entry")
            continue
        data = contents[name]
        encoded = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
        require(digest == "sha256=" + encoded and size == str(len(data)), f"RECORD mismatch {name}")


def audit(out, files):
    wheel = out / f"{STEM}-py3-none-any.whl"
    sdist = out / f"{STEM}.tar.gz"
    info = f"{STEM}.dist-info/"
    with zipfile.ZipFile(wheel) as z:
        contents = {n: z.read(n) for n in z.namelist()}
        require(len(contents) == len(z.namelist()), "Duplicate wheel entry")
    verify_record(contents, info + "RECORD")
    for path, data in contents.items():
        require(not PRIVATE.search(data), path)
    entry = contents[info + "entry_points.txt"].decode().splitlines()
    require(entry == ["[console_scripts]", "sweepgauge = sweepgauge.cli:main"], "Unexpected commands")
    expected = {n[4:]: d for n, d in files.items() if n.startswith("src/")}
    for name in ("LICENSE", "THIRD_PARTY.md"):
        expected[info + "licenses/" + name] = files[name]
    meta = BytesParser().parsebytes(contents[info + "METADATA"])
    require(meta["Description-Content-Type"] == "text/markdown", "Description type")
    require(meta.get_payload(decode=True).splitlines() == files["PACKAGE.md"].splitlines(), "Package summary")
    for key, value in {
        "Name": PROJECT["name"],
        "Version": VERSION,
        "License-Expression": "MIT",
        "Requires-Python": ",".join(sorted(PROJECT["requires-python"].split(","))),
    }.items():
        require(meta[key] == value, key)
    for name in ("METADATA", "RECORD", "WHEEL", "entry_points.txt", "top_level.txt"):
        contents.pop(info + name)
    compare(contents, expected)
    with tarfile.open(sdist) as t:
        contents = {}
        for item in t:
            path = PurePosixPath(item.name)
            require(path.parts[0] == STEM and ".." not in path.parts, item.name)
            if item.isdir():
                continue
            name = path.relative_to(STEM).as_posix()
            require(item.isfile() and name not in contents, name)
            contents[name] = t.extractfile(item).read()
    for name in list(contents):
        if name in ("setup.cfg", "PKG-INFO") or name.startswith("src/sweepgauge.egg-info/"):
            require(not PRIVATE.search(contents.pop(name)), name)
    compare(
        contents,
        {n: d for n, d in files.items() if not n.startswith(".") or n.startswith(".github/workflows/")},
    )
    for path in (wheel, sdist):
        print(hashlib.sha256(path.read_bytes()).hexdigest(), path.name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["stage", "audit"])
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    (stage if args.action == "stage" else audit)(args.directory, inventory())
