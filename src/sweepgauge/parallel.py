"""Optional spawned worker processes for independent geometry tasks."""

from __future__ import annotations

import contextlib
import math
import multiprocessing
import pickle
import time
from collections.abc import Callable, Iterable
from multiprocessing.connection import wait
from typing import Any, cast

from .errors import ConfigError, MeasurementError

MAX_JOBS = 64
_POLL_S = 0.1
_JOIN_S = 5.0


def validate_jobs(jobs: int) -> int:
    if type(jobs) is not int or not 1 <= jobs <= MAX_JOBS:
        raise ConfigError(f"jobs must be an integer from 1 to {MAX_JOBS}")
    return jobs


def validate_timeout(timeout_s: float | None) -> float | None:
    if timeout_s is None:
        return None
    if (
        isinstance(timeout_s, bool)
        or not isinstance(timeout_s, (int, float))
        or not math.isfinite(timeout_s)
        or timeout_s <= 0
    ):
        raise ConfigError("timeout_s must be a positive finite number of seconds")
    return float(timeout_s)


def _send(conn: Any, payload: tuple[Any, ...]) -> None:
    conn.send_bytes(pickle.dumps(payload, protocol=pickle.HIGHEST_PROTOCOL))


def _worker_loop(
    conn: Any,
    function: Callable[[Any], Any],
    assignments: list[tuple[int, Any]],
    initializer: Callable[..., None],
    initargs: tuple[Any, ...],
) -> None:
    """Run a fixed task slice, reporting starts and results over a public pipe."""
    try:
        initializer(*initargs)
    except BaseException as exc:
        with contextlib.suppress(Exception):
            _send(conn, ("init_error", type(exc).__name__, str(exc)[:500]))
        conn.close()
        return
    for index, item in assignments:
        try:
            _send(conn, ("start", index))
            result = function(item)
            _send(conn, ("result", index, result))
        except BaseException as exc:
            try:
                _send(conn, ("exception", index, exc))
            except BaseException:
                with contextlib.suppress(Exception):
                    _send(conn, ("error", index, type(exc).__name__, str(exc)[:500]))
            conn.close()
            return
    conn.close()


def _shutdown(processes: list[Any], connections: list[Any]) -> None:
    """Close pipes, join briefly, then kill and reap any remaining child."""
    for conn in connections:
        with contextlib.suppress(Exception):
            conn.close()
    deadline = time.monotonic() + _POLL_S
    for process in processes:
        with contextlib.suppress(Exception):
            if process.is_alive():
                process.join(timeout=max(0.0, deadline - time.monotonic()))
    for process in processes:
        with contextlib.suppress(Exception):
            if process.is_alive():
                process.kill()
    for process in processes:
        with contextlib.suppress(Exception):
            process.join(timeout=_JOIN_S)


def _worker_failed() -> MeasurementError:
    return MeasurementError(
        "A worker process terminated before completing; results are incomplete",
        code="WORKER_FAILED",
        location="jobs",
        remediation="retry without --timeout-s or inspect the native backend",
    )


def _worker_timeout(limit: float) -> MeasurementError:
    return MeasurementError(
        f"A worker did not finish within {limit:g} s; results are incomplete",
        code="WORKER_TIMEOUT",
        location="jobs",
        remediation="increase --timeout-s or omit it for an unbounded in-process run",
    )


def parallel_map[T, R](
    function: Callable[[T], R],
    tasks: Iterable[T],
    *,
    jobs: int,
    initializer: Callable[..., None],
    initargs: tuple[Any, ...],
    timeout_s: float | None = None,
) -> list[R]:
    """Run independent tasks in spawned workers and preserve input order.

    A crashed, hung or failing worker fails the whole study instead of leaving
    a partial pass. Only public :mod:`multiprocessing` primitives are used.
    """
    items = list(tasks)
    configured = validate_jobs(jobs)
    limit = validate_timeout(timeout_s)
    if not items:
        return []
    workers = min(configured, len(items))
    if workers <= 1 and limit is None:
        initializer(*initargs)
        return [function(item) for item in items]

    context = multiprocessing.get_context("spawn")
    results: list[R | None] = [None] * len(items)
    assignments = {
        worker: [(i, items[i]) for i in range(worker, len(items), workers)] for worker in range(workers)
    }
    remaining = {worker: len(items_for_worker) for worker, items_for_worker in assignments.items()}
    state: dict[int, dict[str, Any]] = {}
    processes: list[Any] = []
    connections: list[Any] = []
    try:
        for worker, assigned in assignments.items():
            receiver, sender = context.Pipe(duplex=False)
            process = context.Process(
                target=_worker_loop, args=(sender, function, assigned, initializer, initargs)
            )
            process.start()
            sender.close()
            state[worker] = {
                "process": process,
                "conn": receiver,
                "deadline": None if limit is None else time.monotonic() + limit,
            }
            processes.append(process)
            connections.append(receiver)

        while any(remaining.values()):
            active = [worker for worker in sorted(remaining) if remaining[worker]]
            now = time.monotonic()
            if limit is None:
                wait_for = _POLL_S
            else:
                soonest = min(state[worker]["deadline"] for worker in active)
                wait_for = max(0.0, min(_POLL_S, soonest - now))
            wait([state[worker]["conn"] for worker in active], wait_for)

            for worker in active:
                if not remaining[worker]:
                    continue
                entry = state[worker]
                conn = entry["conn"]
                while remaining[worker]:
                    try:
                        available = conn.poll()
                    except (EOFError, OSError):
                        if not remaining[worker]:
                            break
                        raise _worker_failed() from None
                    if not available:
                        break
                    try:
                        payload = pickle.loads(conn.recv_bytes())
                    except (EOFError, OSError):
                        raise _worker_failed() from None
                    kind = payload[0]
                    if kind == "start":
                        if limit is not None:
                            entry["deadline"] = time.monotonic() + limit
                    elif kind == "result":
                        index = payload[1]
                        results[index] = payload[2]
                        remaining[worker] -= 1
                        if limit is not None and remaining[worker]:
                            entry["deadline"] = time.monotonic() + limit
                    elif kind == "exception":
                        raise payload[2]
                    elif kind == "init_error":
                        raise MeasurementError(
                            f"Worker initializer failed: {payload[1]}: {payload[2]}",
                            code="WORKER_FAILED",
                            location="jobs",
                            remediation="inspect the initializer and retry",
                        )
                    else:
                        raise MeasurementError(
                            f"Worker task failed: {payload[1]}: {payload[2]}",
                            code="WORKER_FAILED",
                            location="jobs",
                            remediation="inspect the task callable and retry",
                        )
                if not remaining[worker]:
                    continue
                if not entry["process"].is_alive():
                    raise _worker_failed()
                if limit is not None and time.monotonic() >= entry["deadline"]:
                    raise _worker_timeout(limit)
    except BaseException:
        _shutdown(processes, connections)
        raise
    _shutdown(processes, connections)
    return cast(list[R], results)
