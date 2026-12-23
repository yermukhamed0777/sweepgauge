"""Validate public links against the exact paths in the release inventory."""

import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[2]


def test_all_public_markdown_targets_are_shipped():
    inventory = (ROOT / "release-files.txt").read_text(encoding="utf8").splitlines()
    assert inventory == sorted(set(inventory))
    # Repository templates under .github are intentionally omitted from the sdist.
    paths = [ROOT / name for name in inventory if name.endswith(".md") and not name.startswith(".")]
    assert set((ROOT / "docs").glob("*.md")) <= set(paths)
    for path in paths:
        assert path.relative_to(ROOT).as_posix() in inventory
        text = path.read_text(encoding="utf8")
        links = re.findall(r"\]\(<?([^\s)>]+)", text) + re.findall(r"^\[[^]]+\]:\s*<?([^\s>]+)", text, re.M)
        for link in links:
            target = urlsplit(link)
            if target.scheme in {"http", "https", "mailto"}:
                continue
            assert not target.netloc and not target.scheme
            file = (path.parent / unquote(target.path)).resolve() if target.path else path
            assert file.is_file() and file.relative_to(ROOT).as_posix() in inventory, (path, link)
