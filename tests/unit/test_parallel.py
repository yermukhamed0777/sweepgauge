"""Worker-pool ordering, timeout and crash reporting without a native backend."""

from __future__ import annotations

import importlib
import multiprocessing
import sys
import time

import pytest

from sweepgauge.errors import ConfigError, MeasurementError
from sweepgauge.parallel import parallel_map, validate_timeout

WORKER = """
import os, time
def noop():
    return None
def echo(value):
    return value
def sleep_forever(value):
    time.sleep(60)
    return value
def die(value):
    os._exit(7)
def boom(value):
    raise RuntimeError("task exploded")
"""


@pytest.fixture
def worker(tmp_path, monkeypatch):
    path = tmp_path / "sweepgauge_parallel_test_worker.py"
    path.write_text(WORKER, encoding="utf8")
    monkeypatch.syspath_prepend(str(tmp_path))
    module = importlib.import_module("sweepgauge_parallel_test_worker")
    try:
        yield module
    finally:
        sys.modules.pop("sweepgauge_parallel_test_worker", None)


def test_parallel_map_preserves_order(worker) -> None:
    result = parallel_map(worker.echo, [3, 1, 2], jobs=2, initializer=worker.noop, initargs=(), timeout_s=10)
    assert result == [3, 1, 2]


def test_timeout_kills_hung_workers(worker) -> None:
    started = time.monotonic()
    with pytest.raises(MeasurementError) as exc:
        parallel_map(
            worker.sleep_forever,
            [1, 2],
            jobs=2,
            initializer=worker.noop,
            initargs=(),
            timeout_s=0.5,
        )
    assert exc.value.code == "WORKER_TIMEOUT"
    assert time.monotonic() - started < 15


def test_crashed_worker_reports_failure(worker) -> None:
    with pytest.raises(MeasurementError) as exc:
        parallel_map(worker.die, [1, 2], jobs=2, initializer=worker.noop, initargs=(), timeout_s=10)
    assert exc.value.code == "WORKER_FAILED"


def test_single_job_timeout_kills_hung_worker(worker) -> None:
    started = time.monotonic()
    with pytest.raises(MeasurementError) as exc:
        parallel_map(
            worker.sleep_forever,
            [1],
            jobs=1,
            initializer=worker.noop,
            initargs=(),
            timeout_s=0.2,
        )
    assert exc.value.code == "WORKER_TIMEOUT"
    assert time.monotonic() - started < 15


def test_single_job_timeout_reports_crashed_worker(worker) -> None:
    with pytest.raises(MeasurementError) as exc:
        parallel_map(
            worker.die,
            [1],
            jobs=1,
            initializer=worker.noop,
            initargs=(),
            timeout_s=10.0,
        )
    assert exc.value.code == "WORKER_FAILED"


def test_task_exception_is_reraised_and_reaped(worker) -> None:
    before = len(multiprocessing.active_children())
    with pytest.raises(RuntimeError, match="task exploded"):
        parallel_map(
            worker.boom,
            [1, 2],
            jobs=2,
            initializer=worker.noop,
            initargs=(),
            timeout_s=10,
        )
    assert len(multiprocessing.active_children()) <= before


@pytest.mark.parametrize(("task", "timeout_s"), [("sleep_forever", 0.5), ("die", 10.0)])
def test_no_alive_children_after_failure(worker, task, timeout_s) -> None:
    before = len(multiprocessing.active_children())
    with pytest.raises(MeasurementError):
        parallel_map(
            getattr(worker, task),
            [1, 2],
            jobs=2,
            initializer=worker.noop,
            initargs=(),
            timeout_s=timeout_s,
        )
    assert len(multiprocessing.active_children()) <= before


def test_single_job_timeout_preserves_order(worker) -> None:
    plain = parallel_map(worker.echo, [3, 1, 2], jobs=1, initializer=worker.noop, initargs=())
    timed = parallel_map(
        worker.echo,
        [3, 1, 2],
        jobs=1,
        initializer=worker.noop,
        initargs=(),
        timeout_s=5.0,
    )
    assert timed == plain == [3, 1, 2]


def test_failure_during_large_queue_reaps_siblings_and_allows_restart(worker) -> None:
    before = {p.pid for p in multiprocessing.active_children()}
    with pytest.raises(MeasurementError) as exc:
        parallel_map(worker.echo, range(120), jobs=4, initializer=worker.die, initargs=(0,), timeout_s=15)
    assert exc.value.code == "WORKER_FAILED"
    assert {p.pid for p in multiprocessing.active_children()} <= before
    assert parallel_map(
        worker.echo, range(120), jobs=4, initializer=worker.noop, initargs=(), timeout_s=15
    ) == list(range(120))


def test_empty_tasks_return_without_initializer(worker) -> None:
    assert parallel_map(worker.echo, [], jobs=1, initializer=worker.noop, initargs=(), timeout_s=0.2) == []


@pytest.mark.parametrize("value", [0, -1, float("nan"), float("inf"), True])
def test_invalid_timeout_rejected(value) -> None:
    with pytest.raises(ConfigError):
        validate_timeout(value)


def test_positive_timeout_accepts_int() -> None:
    assert validate_timeout(2) == 2.0
    assert validate_timeout(None) is None
