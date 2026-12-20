from collections import Counter
from pathlib import Path

import pytest
from conftest import AnalyticBackend, make_config

from sweepgauge.analysis import analyze


@pytest.mark.parametrize("endpoint", [0.05, 0.2, 0.01])
def test_inconsistent_motion_bound(tmp_path: Path, endpoint: float) -> None:
    cfg = make_config(tmp_path)
    r = analyze(cfg, AnalyticBackend(lambda q: (endpoint if q == 0 else 4.0, 0.0, True), radius=0.001))
    assert r.exit_code == (1 if endpoint < 0.05 else 3)
    assert any(d.code == "BOUND_CONTRADICTION" for d in r.diagnostics)
    assert r.counts["screened_leaves"] == 0


@pytest.mark.parametrize(
    "mode, gap", [("uniform", 1.0), ("adaptive", 0.0), ("adaptive", 0.05), ("adaptive", 4.0)]
)
def test_counts(tmp_path: Path, mode: str, gap: float) -> None:
    cfg = make_config(tmp_path, mode=mode, intervals=3 if mode == "uniform" else None, max_depth=2)
    doc = analyze(cfg, AnalyticBackend(lambda q: (gap, 0.0, True), radius=1.0)).normalized()
    counts = doc["result"]["counts"]
    classes = Counter(x["classification"] for x in doc["interval_leaves"])
    for k, c in zip(
        ["screened", "witness", "unresolved", "uniform"],
        ["SCREENED_UNDER_ASSUMPTIONS", "WITNESS", "UNRESOLVED", "UNSCREENED_UNIFORM"],
        strict=True,
    ):
        assert counts[k + "_leaves"] == classes[c]
    assert sum(classes.values()) == counts["leaves"]
    assert len(doc["uncertainty"]["unresolved_leaf_bounds"]) == counts["unresolved_leaves"]
