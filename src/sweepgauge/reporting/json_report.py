"""Strict, deterministic engineering JSON (no runtime metadata, no nonstandard numbers)."""

from __future__ import annotations

import json
from pathlib import Path

from ..analysis import Result


def write_json(result: Result, path: Path) -> None:
    data = result.to_json_ready()
    text = json.dumps(data, indent=2, ensure_ascii=True, allow_nan=False, sort_keys=False)
    path.write_text(text + "\n", encoding="utf-8")
