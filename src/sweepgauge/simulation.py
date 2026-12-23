"""Seeded Monte Carlo studies of rigid build errors on synchronized paths."""

from __future__ import annotations

import json
import math
import random
import tempfile
from dataclasses import asdict, replace
from itertools import combinations
from pathlib import Path
from typing import Any

from .analysis import STATUS_FAIL, STATUS_SCREENED, STATUS_UNRESOLVED, TOOL_VERSION
from .assembly import _pair, _verify
from .errors import ConfigError, OutputError
from .geometry.occt import _load_part, _occt, backend_version
from .geometry.protocol import ImportMetadata
from .mechanism import Assembly, Tolerance
from .parallel import parallel_map, validate_jobs, validate_timeout

_WORKER_STATE: tuple[Any, dict[str, Any], dict[str, ImportMetadata]] | None = None


def _draw(model: Assembly, rng: random.Random) -> tuple[Assembly, dict[str, Any]]:
    links = []
    errors = {}
    for link in model.links:
        limits = link.tolerance
        z = rng.uniform(-1, 1)
        angle = rng.uniform(0, 2 * math.pi)
        radius = limits.mount_mm * rng.random() ** (1 / 3)
        projected = radius * math.sqrt(1 - z * z)
        mount = (projected * math.cos(angle), projected * math.sin(angle), radius * z)
        index = rng.uniform(-limits.index_deg, limits.index_deg)
        material = rng.uniform(0, limits.material_mm)
        errors[link.part.id] = dict(mount_mm=mount, index_deg=index, material_mm=material)
        links.append(
            replace(
                link, mount=mount, values=tuple(x + index for x in link.values), tolerance=Tolerance(material)
            )
        )
    return replace(model, links=tuple(links)), errors


def _wilson(count: int, n: int) -> tuple[float, float]:
    z = 1.959963984540054
    p = count / n
    center = p + z * z / (2 * n)
    width = z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n)
    scale = 1 + z * z / n
    return (0.0 if count == 0 else (center - width) / scale, 1.0 if count == n else (center + width) / scale)


def _evaluate_trial(
    draw: Assembly,
    errors: dict[str, Any],
    index: int,
    api: Any,
    solids: dict[str, Any],
    meta: dict[str, ImportMetadata],
) -> tuple[dict[str, Any], list[tuple[tuple[str, str], str]]]:
    extra = {v.part.id: v.tolerance.material_mm for v in draw.links}
    worst = STATUS_SCREENED
    issues = []
    states: list[tuple[tuple[str, str], str]] = []
    for a, b in combinations(solids, 2):
        target = draw.checks.required_gap_mm + extra[a] + extra[b]
        trial = replace(draw, checks=replace(draw.checks, required_gap_mm=target))
        result = _pair(trial, api, solids, meta, a, b)
        state = result["status"]
        states.append(((a, b), state))
        if state != STATUS_SCREENED:
            issues.append(dict(pair=[a, b], status=state, target_mm=target, critical=result["critical"]))
            if worst != STATUS_FAIL:
                worst = state
    return dict(draw=index, errors=errors, status=worst, issues=issues), states


def _init_worker(model: Assembly) -> None:
    global _WORKER_STATE
    api = _occt()
    solids = {}
    meta = {}
    for link in model.links:
        solids[link.part.id], meta[link.part.id] = _load_part(link.part, api)
    _WORKER_STATE = (api, solids, meta)


def _worker_trial(
    task: tuple[int, Assembly, dict[str, Any]],
) -> tuple[dict[str, Any], list[tuple[tuple[str, str], str]]]:
    if _WORKER_STATE is None:
        raise RuntimeError("Simulation worker state was not initialized")
    index, draw, errors = task
    api, solids, meta = _WORKER_STATE
    return _evaluate_trial(draw, errors, index, api, solids, meta)


def simulate(
    model: Assembly,
    *,
    samples: int,
    seed: int,
    out: Path,
    jobs: int = 1,
    timeout_s: float | None = None,
) -> dict[str, Any]:
    """Use one draw per component per build, shared by all poses and pairs."""
    out = Path(out).absolute()
    if out.exists() or out.is_symlink():
        raise OutputError("Use a new simulation folder")
    validate_jobs(jobs)
    validate_timeout(timeout_s)
    n = len(model.links)
    if (
        type(samples) is not int
        or not 1 <= samples <= 10000
        or type(seed) is not int
        or not 0 <= seed < 2**63
        or samples * model.max_poses * n * (n - 1) // 2 > 2000000
    ):
        raise ConfigError(
            "Use 1..10000 draws, a nonnegative 63-bit seed and at most 2000000 possible queries",
            location="simulation",
            remediation="reduce --samples or the per-pair pose budget and check --seed",
        )
    _verify(model)
    rng = random.Random(seed)
    states = (STATUS_FAIL, STATUS_SCREENED, STATUS_UNRESOLVED)
    totals = dict.fromkeys(states, 0)
    pair_keys = [(link_a.part.id, link_b.part.id) for link_a, link_b in combinations(model.links, 2)]
    pairs = {key: dict.fromkeys(states, 0) for key in pair_keys}
    trials = []
    results: list[tuple[dict[str, Any], list[tuple[tuple[str, str], str]]]]
    if jobs == 1 and timeout_s is None:
        api = _occt()
        solids = {}
        meta = {}
        for link in model.links:
            solids[link.part.id], meta[link.part.id] = _load_part(link.part, api)
        results = []
        for i in range(samples):
            draw, errors = _draw(model, rng)
            results.append(_evaluate_trial(draw, errors, i, api, solids, meta))
    else:
        plans = []
        for i in range(samples):
            draw, errors = _draw(model, rng)
            plans.append((i, draw, errors))
        results = parallel_map(
            _worker_trial,
            plans,
            jobs=jobs,
            initializer=_init_worker,
            initargs=(model,),
            timeout_s=timeout_s,
        )
    for trial, states_list in results:
        totals[trial["status"]] += 1
        trials.append(trial)
        for key, state in states_list:
            pairs[key][state] += 1
    _verify(model)
    failures = totals[STATUS_FAIL]
    unknown = totals[STATUS_UNRESOLVED]
    doc = dict(
        schema_version=2,
        command="simulate",
        version=TOOL_VERSION,
        kernel=backend_version(),
        name=model.name,
        status="SIMULATION_COMPLETE",
        exit_code=0,
        seed=seed,
        samples=samples,
        counts=totals,
        assumptions=(
            "Independent uniform solid ball mounts, uniform signed indexing, "
            "uniform outward material allowances. Fixed per build. Model only."
        ),
        inputs=[
            dict(
                id=v.part.id,
                parent=v.parent,
                motion=asdict(v.motion) if v.motion else None,
                values=v.values,
                tolerances=asdict(v.tolerance),
            )
            for v in model.links
        ],
        sampling=dict(max_depth=model.max_depth, max_poses_per_pair=model.max_poses),
        parts={v.part.id: v.part.digest for v in model.links},
        checks=model.checks.normalized(),
        failure_fraction=failures / samples,
        possible_failure_fraction=(failures + unknown) / samples,
        observed_failure_wilson95=_wilson(failures, samples),
        pairs=[dict(a=a, b=b, counts=c) for (a, b), c in pairs.items()],
        trials=trials,
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        stage = Path(tmp) / "study"
        stage.mkdir()
        (stage / "simulation.json").write_text(json.dumps(doc, allow_nan=False), encoding="utf8")
        if out.exists() or out.is_symlink():
            raise OutputError("Simulation destination appeared during study")
        stage.rename(out)
    return doc
