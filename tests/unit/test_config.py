"""Strict configuration parsing: positive equivalence and negative rules."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import base_dict, load, write_config

from sweepgauge.errors import ConfigError


def test_yaml_and_json_normalize_identically(tmp_path: Path) -> None:  # type: ignore[name-defined]

    obj = base_dict()
    y = load(write_config(tmp_path / "y", obj))
    j = load(write_config(tmp_path / "j", obj, as_json=True))
    assert y.normalized() == j.normalized()
    assert y.sampling.mode == "adaptive"
    assert y.motion.kind == "revolute"


def test_equivalent_json_with_full_prompt_values(tmp_path: Path) -> None:

    obj = base_dict()
    obj["name"] = "rotor"
    cfg = load(write_config(tmp_path / "j", obj, as_json=True))
    assert cfg.name == "rotor"
    assert cfg.checks.required_gap_mm == 0.05
    assert cfg.sampling.max_evaluations == 4097


def test_integer_coordinates_are_real_numbers(tmp_path: Path) -> None:

    cfg = load(write_config(tmp_path / "p", base_dict()))
    assert cfg.motion.origin_mm == (0.0, 0.0, 0.0)
    assert all(isinstance(v, float) for v in cfg.motion.axis)


NEGATIVE: list[tuple[str, object]] = []


def _case(name: str, mutate) -> None:  # type: ignore[no-untyped-def]
    NEGATIVE.append((name, mutate))


_case("unknown_root", lambda d: d.update(extra=1))
_case("unknown_part", lambda d: d["moving"].update(extra="x"))
_case("unknown_motion", lambda d: d["motion"].update(extra=1))
_case("unknown_sampling", lambda d: d["sampling"].update(extra=1))
_case("unknown_checks", lambda d: d["checks"].update(extra=1))
_case("missing_checks", lambda d: d.pop("checks"))
_case("unsupported_version", lambda d: d.update(schema_version=2))
_case("bad_units", lambda d: d.update(units="inch"))
_case("bool_number", lambda d: d["motion"].update(end_deg=True))
_case("string_number", lambda d: d["motion"].update(end_deg="1.0"))
_case("nan", lambda d: d["motion"].update(end_deg=float("nan")))
_case("zero_axis", lambda d: d["motion"].update(axis=[0, 0, 0]))
_case("tiny_axis", lambda d: d["motion"].update(axis=[1e-15, 0, 0]))
_case("bad_vector_length", lambda d: d["motion"].update(axis=[0, 1]))
_case("zero_span", lambda d: d["motion"].update(start_deg=1, end_deg=1))
_case("negative_span", lambda d: d["motion"].update(start_deg=2, end_deg=1))
_case("span_over_360", lambda d: d["motion"].update(start_deg=0, end_deg=360.5))
_case("zero_gap", lambda d: d["checks"].update(required_gap_mm=0))
_case("negative_gap", lambda d: d["checks"].update(required_gap_mm=-1))
_case("zero_allowance", lambda d: d["checks"].update(numerical_allowance_mm=0))
_case("band_over_allowance", lambda d: d["checks"].update(contact_band_mm=0.01))
_case("allowance_over_gap", lambda d: d["checks"].update(numerical_allowance_mm=1.0))
_case("zero_volume_tolerance", lambda d: d["checks"].update(volume_tolerance_mm3=0))
_case("bad_depth", lambda d: d["sampling"].update(max_depth=25))
_case("negative_depth", lambda d: d["sampling"].update(max_depth=-1))
_case("budget_too_small", lambda d: d["sampling"].update(max_evaluations=2))
_case("zero_min_span", lambda d: d["sampling"].update(min_span_deg=0))
_case("bad_mode", lambda d: d["sampling"].update(mode="random"))
_case("mixed_uniform", lambda d: d["sampling"].update(mode="uniform", intervals=4))
_case("mixed_adaptive", lambda d: d["sampling"].update(intervals=4))
_case("bad_intervals", lambda d: d["sampling"].update(mode="uniform", intervals=0, max_evaluations=100))
_case(
    "fractional_intervals", lambda d: d["sampling"].update(mode="uniform", intervals=1.5, max_evaluations=100)
)
_case(
    "insufficient_uniform_budget",
    lambda d: d["sampling"].update(mode="uniform", intervals=10, max_evaluations=10),
)
_case("absolute_path", lambda d: d["moving"].update(file="C:/tmp/a.step"))
_case("parent_path", lambda d: d["moving"].update(file="../a.step"))
_case("url", lambda d: d["moving"].update(file="https://example/a.step"))
_case("unc", lambda d: d["moving"].update(file="\\\\server\\share\\a.step"))
_case("wrong_extension", lambda d: d["moving"].update(file="a.txt"))
_case("same_ids_case", lambda d: d["fixed"].update(id="A"))
_case("bad_id", lambda d: d["moving"].update(id="1abc"))
_case("long_id", lambda d: d["moving"].update(id="a" * 65))
_case("missing_file", lambda d: d["moving"].update(file="missing.step"))
_case("bad_kind", lambda d: d["motion"].update(kind="helical"))


@pytest.mark.parametrize("name,mutate", NEGATIVE, ids=[n for n, _ in NEGATIVE])
def test_negative_rules(tmp_path: Path, name: str, mutate) -> None:  # type: ignore[no-untyped-def]

    obj = base_dict()
    mutate(obj)
    (tmp_path / "a.step").write_bytes(b"dummy")
    (tmp_path / "b.step").write_bytes(b"dummy")
    path = tmp_path / "bad.yaml"
    path.write_text(json.dumps(obj), encoding="utf-8")  # JSON is also valid YAML
    with pytest.raises(ConfigError):
        load(path)


def test_duplicate_yaml_key(tmp_path: Path) -> None:

    text = """schema_version: 1
name: t
units: mm
moving: {id: a, file: a.step}
moving: {id: a, file: a.step}
fixed: {id: b, file: b.step}
motion: {kind: revolute, axis: [0,0,1], start_deg: 0, end_deg: 1}
sampling: {mode: adaptive, max_depth: 8, max_evaluations: 4097, min_span_deg: 0.0001}
checks:
  required_gap_mm: 0.05
  numerical_allowance_mm: 0.000001
  contact_band_mm: 0.000001
  volume_tolerance_mm3: 0.000000001
"""
    (tmp_path / "a.step").write_bytes(b"dummy")
    (tmp_path / "b.step").write_bytes(b"dummy")
    p = tmp_path / "dup.yaml"
    p.write_text(text, encoding="utf-8")
    with pytest.raises(ConfigError):
        load(p)


def test_duplicate_json_key(tmp_path: Path) -> None:

    (tmp_path / "a.step").write_bytes(b"dummy")
    (tmp_path / "b.step").write_bytes(b"dummy")
    p = tmp_path / "dup.json"
    p.write_text('{"schema_version":1,"schema_version":2}', encoding="utf-8")
    with pytest.raises(ConfigError):
        load(p)


def test_multiple_documents_and_alias(tmp_path: Path) -> None:

    (tmp_path / "a.step").write_bytes(b"dummy")
    (tmp_path / "b.step").write_bytes(b"dummy")
    p = tmp_path / "multi.yaml"
    p.write_text("a: 1\n---\nb: 2\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load(p)
    p.write_text("x: &v 1\ny: *v\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load(p)


def test_unsafe_tag_and_non_string_key(tmp_path: Path) -> None:

    (tmp_path / "a.step").write_bytes(b"dummy")
    (tmp_path / "b.step").write_bytes(b"dummy")
    p = tmp_path / "unsafe.yaml"
    p.write_text("x: !!python/object/apply:os.system ['echo hi']\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load(p)
    p.write_text("1: value\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load(p)


def test_empty_and_oversize(tmp_path: Path) -> None:

    p = tmp_path / "empty.yaml"
    p.write_text("", encoding="utf-8")
    with pytest.raises(ConfigError):
        load(p)
    p.write_text("x: '" + "a" * 70000 + "'\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load(p)


def test_json_nan_rejected(tmp_path: Path) -> None:

    (tmp_path / "a.step").write_bytes(b"dummy")
    (tmp_path / "b.step").write_bytes(b"dummy")
    obj = base_dict()
    obj["motion"]["end_deg"] = float("nan")
    p = tmp_path / "nan.json"
    p.write_text(json.dumps(obj), encoding="utf-8")
    with pytest.raises(ConfigError):
        load(p)
