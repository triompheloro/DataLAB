# SPDX-License-Identifier: AGPL-3.0-or-later
"""The query service's internal interface: submit, page, cancel (query-engine.md, "Executor").

`QueryService` owns a pool of worker processes and one thread that moves messages, starts queries
in the order of `Admission`, enforces time budgets and cancellation, and replaces a worker that
died or did not obey. A worker is killed only when it fails to stop within the grace period of a
cancellation, or when it is gone; a cancelled query otherwise leaves its worker in place. The API
service calls `submit` or `submit_group` with the caller's `QueryContext`; the service reads no
catalogue and no other data than the plan's scans.
"""

import contextlib
import json
import logging
import multiprocessing
import os
import queue
import shutil
import signal
import threading
import uuid
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from multiprocessing.connection import Connection, wait
from multiprocessing.process import BaseProcess
from pathlib import Path
from types import TracebackType
from typing import Final, cast

import pyarrow as pa  # type: ignore[import-untyped]  # pyarrow ships no type stubs
from datalab_common.clock import Clock, SystemClock
from datalab_common.errors import (
    ConflictError,
    InternalError,
    NotFoundError,
    PermissionDeniedError,
    ValidationFailedError,
)
from datalab_common.query_context import QueryContext

from datalab_query.executor import worker as worker_module
from datalab_query.executor.admission import Admission, Ticket
from datalab_query.executor.errors import (
    QueryCancelledError,
    QueryError,
    QueryTimeoutError,
    QueryTooLargeError,
    QueryWorkerLostError,
)
from datalab_query.executor.worker import WorkerLimits
from datalab_query.planner.plan import ExtractSource, QueryRequest, Scan, parse_plan

LOG: Final = logging.getLogger("datalab_query")
TICK_SECONDS: Final = 0.02
START_TIMEOUT_SECONDS: Final = 60.0
REJECTIONS: Final = {"PermissionDeniedError": PermissionDeniedError}
METADATA_KEY: Final = b"datalab"


@dataclass(frozen=True, slots=True)
class ExecutorConfig:
    storage_root: Path
    spill_path: Path
    workers: int
    threads: int
    memory_mb: int
    spill_mb: int
    per_user_limit: int
    time_budget_seconds: float
    batch_rows: int
    cancel_grace_seconds: float
    # Waiting queries one user may have (running ones are limited by `per_user_limit`).
    queue_limit: int = 64
    # Batches a worker may send ahead of what the caller has read.
    buffer_batches: int = 8
    # A result larger than this fails as too large; one whose caller stops reading is dropped.
    max_result_bytes: int = 1024 * 1024 * 1024
    consumer_idle_seconds: float = 60.0


def logical_type(arrow: pa.DataType) -> str:
    """The logical type of the expression language for an Arrow type (data-queries.md)."""
    checks = (
        (pa.types.is_boolean, "boolean"),
        (pa.types.is_integer, "integer"),
        (pa.types.is_floating, "number"),
        (pa.types.is_decimal, "decimal"),
        (pa.types.is_string, "text"),
        (pa.types.is_large_string, "text"),
        (pa.types.is_dictionary, "text"),
        (pa.types.is_date, "date"),
        (pa.types.is_timestamp, "datetime"),
        (pa.types.is_time, "time"),
        (pa.types.is_duration, "duration"),
        (pa.types.is_list, "list"),
    )
    return next((name for check, name in checks if check(arrow)), "text")


class QueryHandle:
    """The caller's side of one query: its batches, its outcome and its cancellation."""

    def __init__(self, query_id: uuid.UUID, versions: dict[str, int], owner: QueryService) -> None:
        self.query_id = query_id
        self._versions = versions
        self._owner = owner
        self._items: queue.Queue[tuple[str, object]] = queue.Queue()
        self._schema: pa.Schema | None = None
        self.running = False
        self.last_read = 0.0
        self.row_count: int | None = None
        self.duration_ms: int | None = None

    def _put(self, kind: str, value: object = None) -> None:
        self._items.put((kind, value))

    def _drain(self) -> None:
        """Drop what was not read (a failed or abandoned result keeps nothing in memory)."""
        while True:
            try:
                self._items.get_nowait()
            except queue.Empty:
                return

    def batches(self, timeout: float | None = None) -> Iterator[pa.RecordBatch]:
        """The record batches as they arrive; raises the query's error, if it failed."""
        while True:
            kind, value = self._items.get(timeout=timeout)
            self._owner.consumed(self, kind)
            if kind == "schema":
                self._schema = value
            elif kind == "batch":
                yield value
            elif kind == "error":
                raise value  # type: ignore[misc]
            else:
                return

    def table(self, timeout: float | None = None) -> pa.Table:
        """The whole result, with the `datalab` metadata of the result format."""
        batches = list(self.batches(timeout))
        if self._schema is None:  # a result starts with its schema
            raise InternalError("the result has no schema")
        table = pa.Table.from_batches(batches, self._schema)
        meta = {
            "query_id": str(self.query_id),
            "columns": [
                {"name": field.name, "type": logical_type(field.type)} for field in self._schema
            ],
            "row_count": self.row_count,
            "truncated": False,
            "from_cache": False,
            "dataset_versions": self._versions,
            "masked_columns": [],
            "depends_on_viewer": False,
            "duration_ms": self.duration_ms,
        }
        return table.replace_schema_metadata({METADATA_KEY: json.dumps(meta).encode()})

    def close(self) -> None:
        """The client went away: cancel the query if it has not finished."""
        self._owner.cancel_by_id(self.query_id, "disconnect")


@dataclass(eq=False)
class _Worker:
    index: int
    process: BaseProcess
    connection: Connection
    ready: bool = False
    query: _Query | None = None


@dataclass(eq=False)
class _Query:
    request: QueryRequest
    handle: QueryHandle
    budget: float
    worker: _Worker | None = None
    started: float = 0.0
    schema: pa.Schema | None = None
    cancel_reason: str | None = None
    kill_at: float | None = None
    rows: int = 0
    bytes: int = 0
    finished: bool = field(default=False)

    @property
    def id(self) -> str:
        return str(self.request.query_id)


class QueryService:
    def __init__(self, config: ExecutorConfig, clock: Clock | None = None) -> None:
        self._config = config
        self._clock = clock or SystemClock()
        self._context = multiprocessing.get_context("spawn")
        self._lock = threading.RLock()
        self._admission = Admission(
            pool_size=config.workers,
            per_user_limit=config.per_user_limit,
            queue_limit=config.queue_limit,
        )
        self._workers: list[_Worker] = []
        self._queries: dict[str, _Query] = {}
        self._order: list[object] = []
        self._next_index = 0
        self._stopping = False
        self._wake_read, self._wake_write = self._context.Pipe(duplex=False)
        self._thread = threading.Thread(target=self._loop, name="query-service", daemon=True)

    # --- Lifecycle ---------------------------------------------------------------------------

    def __enter__(self) -> QueryService:
        self.start()
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        self.close()

    def start(self) -> None:
        self._config.spill_path.mkdir(parents=True, exist_ok=True)
        for leftover in self._config.spill_path.glob("worker-*"):
            shutil.rmtree(leftover, ignore_errors=True)
        with self._lock:
            for _ in range(self._config.workers):
                self._spawn()
        self._thread.start()
        deadline = self._clock.monotonic() + START_TIMEOUT_SECONDS
        while self.idle_workers < self._config.workers:
            if self._clock.monotonic() > deadline:
                self.close()
                raise InternalError("the query workers did not start")
            threading.Event().wait(TICK_SECONDS)

    def close(self) -> None:
        with self._lock:
            self._stopping = True
            for worker in list(self._workers):
                with contextlib.suppress(OSError):
                    worker.connection.send(("stop",))
            for query in list(self._queries.values()):
                self._finish(query, QueryCancelledError("shutdown"))
        self._wake()
        if self._thread.is_alive():
            self._thread.join(timeout=5)
        for worker in self._workers:
            worker.process.join(timeout=2)
            if worker.process.is_alive():
                worker.process.kill()
                worker.process.join()
            worker.connection.close()
        self._workers.clear()

    def _spawn(self) -> None:
        mine, theirs = self._context.Pipe()
        limits = WorkerLimits(
            index=self._next_index,
            storage_root=self._config.storage_root,
            spill_path=self._config.spill_path,
            threads=self._config.threads,
            memory_mb=self._config.memory_mb,
            spill_mb=self._config.spill_mb,
        )
        self._next_index += 1
        process = self._context.Process(
            target=worker_module.main, args=(theirs, limits), daemon=True
        )
        process.start()
        theirs.close()
        self._workers.append(_Worker(limits.index, process, mine))

    # --- Observation (tests, health) -------------------------------------------------------

    @property
    def idle_workers(self) -> int:
        with self._lock:
            return sum(1 for w in self._workers if w.ready and w.query is None)

    def worker_pids(self) -> list[int]:
        with self._lock:
            return sorted(w.process.pid for w in self._workers if w.process.pid is not None)

    @property
    def start_order(self) -> list[object]:
        with self._lock:
            return list(self._order)

    # --- Calls -------------------------------------------------------------------------------

    def submit(self, request: QueryRequest) -> QueryHandle:
        return self.submit_group([request])[0]

    def submit_group(self, requests: list[QueryRequest]) -> list[QueryHandle]:
        """Queue the queries of one page: admitted together, refused together."""
        users = {item.context.user_id for item in requests}
        if not requests or len(users) != 1:
            raise ValidationFailedError("a group is the queries of one user")
        for item in requests:
            # What the worker receives must be exactly what was asked (never a silent null).
            if parse_plan(item.plan.model_dump_json()) != item.plan:
                raise ValidationFailedError("the plan cannot be sent unchanged")
        tickets = [Ticket(str(r.query_id), r.context.user_id, r.priority) for r in requests]
        with self._lock:
            if len({t.query_id for t in tickets}) != len(tickets) or any(
                t.query_id in self._queries for t in tickets
            ):
                raise ConflictError("a query id is already in use")
            self._admission.enter(tickets)
            handles = []
            for item in requests:
                handle = QueryHandle(item.query_id, _versions(item), self)
                budget = min(item.time_budget_seconds or 1e9, self._config.time_budget_seconds)
                self._queries[str(item.query_id)] = _Query(item, handle, budget)
                handles.append(handle)
        self._wake()
        return handles

    def cancel(self, query_id: object, context: QueryContext) -> None:
        self._cancel_owned(query_id, context, "user")

    def disconnect(self, query_id: object, context: QueryContext) -> None:
        self._cancel_owned(query_id, context, "disconnect")

    def _cancel_owned(self, query_id: object, context: QueryContext, reason: str) -> None:
        with self._lock:
            query = self._queries.get(str(query_id))
            if query is None or query.request.context.user_id != context.user_id:
                raise NotFoundError("no such query")  # the same answer for another user's query
            self._cancel(query, reason)
        self._wake()

    def consumed(self, handle: QueryHandle, kind: str) -> None:
        """The caller read an item: note it and give the worker a credit for a batch."""
        with self._lock:
            handle.last_read = self._clock.monotonic()
            query = self._queries.get(str(handle.query_id))
            if kind == "batch" and query is not None and query.worker is not None:
                self._send(query.worker, ("credit", query.id))

    def cancel_by_id(self, query_id: object, reason: str) -> None:
        with self._lock:
            if (query := self._queries.get(str(query_id))) is not None:
                self._cancel(query, reason)
        self._wake()

    # --- Internals (under the lock) ---------------------------------------------------------

    def _wake(self) -> None:
        with contextlib.suppress(OSError, ValueError):
            self._wake_write.send(None)

    def _cancel(self, query: _Query, reason: str) -> None:
        if query.finished or query.cancel_reason is not None:
            return
        if query.worker is None:
            if self._admission.withdraw(query.id):
                self._finish(query, _stop_error(reason))
            return
        query.cancel_reason = reason
        query.kill_at = self._clock.monotonic() + self._config.cancel_grace_seconds
        self._send(query.worker, ("cancel", query.id))

    def _send(self, worker: _Worker, message: tuple[object, ...]) -> None:
        try:
            worker.connection.send(message)
        except OSError, ValueError:
            self._lost(worker)

    def _finish(self, query: _Query, error: BaseException | None = None) -> None:
        if query.finished:
            return
        query.finished = True
        self._queries.pop(query.id, None)
        self._admission.leave(query.id)
        handle = query.handle
        handle.running = False
        handle.row_count = query.rows
        handle.duration_ms = (
            int((self._clock.monotonic() - query.started) * 1000) if query.worker else 0
        )
        if query.worker is not None:
            query.worker.query = None
        if error:
            handle._drain()
        handle._put("error" if error else "end", error)

    def _lost(self, worker: _Worker, error: QueryError | None = None) -> None:
        """A worker is gone or must go: end its query and start a replacement."""
        if worker not in self._workers:
            return
        self._workers.remove(worker)
        with contextlib.suppress(OSError, ProcessLookupError):
            if worker.process.pid is not None:
                os.kill(worker.process.pid, signal.SIGKILL)
        worker.process.join(timeout=2)
        worker.connection.close()
        shutil.rmtree(
            self._config.spill_path / f"worker-{worker.index}-{worker.process.pid}",
            ignore_errors=True,
        )
        query = worker.query
        if query is not None:
            self._finish(query, error or QueryWorkerLostError("the worker stopped"))
        LOG.warning("query.worker_replaced")
        if not self._stopping:
            self._spawn()

    def _on_message(self, worker: _Worker, message: tuple[object, ...]) -> None:
        kind = message[0]
        query = worker.query
        if kind == "ready":
            worker.ready = True
        elif query is None:
            return
        elif kind == "schema":
            query.schema = pa.ipc.read_schema(pa.py_buffer(message[1]))
            query.handle._put("schema", query.schema)
        elif kind == "batch":
            batch = pa.ipc.read_record_batch(pa.py_buffer(message[1]), query.schema)
            query.rows += batch.num_rows
            query.bytes += len(cast("bytes", message[1]))
            query.handle._put("batch", batch)
            if query.bytes > self._config.max_result_bytes:
                self._cancel(query, "too_large")
        elif kind == "done":
            self._finish(query)
        elif kind == "error":
            self._finish(query, self._translate(query, str(message[1]), message[2]))

    @staticmethod
    def _translate(query: _Query, kind: str, detail: object) -> BaseException:
        if kind in {"memory", "spill"}:
            return QueryTooLargeError(kind)
        if kind == "cancelled":
            return _stop_error(query.cancel_reason or "user")
        if kind == "rejected" and isinstance(detail, tuple):
            return REJECTIONS.get(detail[0], ValidationFailedError)(str(detail[1]))
        LOG.error("query.failed")
        return InternalError("the engine failed")

    def _pump(self, worker: _Worker) -> None:
        try:
            while worker.connection.poll():
                self._on_message(worker, worker.connection.recv())
        except EOFError, OSError:
            self._lost(worker)
            return
        if not worker.process.is_alive():
            self._lost(worker)

    def _enforce(self, now: float) -> None:
        for worker in list(self._workers):
            query = worker.query
            if query is None:
                continue
            handle = query.handle
            if query.cancel_reason is None and now - query.started >= query.budget:
                self._cancel(query, "timeout")
            elif (
                query.cancel_reason is None
                and handle._items.qsize() >= self._config.buffer_batches
                and now - handle.last_read >= self._config.consumer_idle_seconds
            ):
                self._cancel(query, "abandoned")  # nobody reads: free the worker
            elif query.kill_at is not None and now >= query.kill_at:
                self._lost(worker, _stop_error(query.cancel_reason or "user"))

    def _admit(self) -> None:
        free = [w for w in self._workers if w.ready and w.query is None]
        for unit in self._admission.admit(len(free)):
            for ticket in unit:
                query = self._queries[ticket.query_id]
                worker = free.pop()
                worker.query, query.worker = query, worker
                query.started = self._clock.monotonic()
                query.handle.running = True
                query.handle.last_read = query.started
                self._order.append(query.request.query_id)
                window = query.request.window
                self._send(
                    worker,
                    (
                        "run",
                        query.id,
                        query.request.plan.model_dump_json(),
                        (window.offset, window.limit) if window else None,
                        self._config.batch_rows,
                        self._config.buffer_batches,
                    ),
                )

    def _loop(self) -> None:
        while True:
            with self._lock:
                if self._stopping:
                    return
                by_object: dict[Connection | int, _Worker] = {}
                for worker in self._workers:
                    by_object[worker.connection] = worker
                    by_object[worker.process.sentinel] = worker
            ready = wait([*by_object, self._wake_read], timeout=TICK_SECONDS)
            with self._lock:
                if self._stopping:
                    return
                self._dispatch(ready, by_object)

    def _dispatch(
        self, ready: Sequence[object], by_object: dict[Connection | int, _Worker]
    ) -> None:
        for item in ready:
            if item is self._wake_read:
                while self._wake_read.poll():
                    self._wake_read.recv()
            elif (
                worker := by_object.get(cast("Connection | int", item))
            ) is not None and worker in self._workers:
                self._pump(worker)
        for worker in list(self._workers):
            if not worker.process.is_alive():
                self._pump(worker)
        self._enforce(self._clock.monotonic())
        self._admit()


def _stop_error(reason: str) -> QueryError:
    if reason == "timeout":
        return QueryTimeoutError()
    if reason == "too_large":
        return QueryTooLargeError("size")
    return QueryCancelledError(reason)


def _versions(request: QueryRequest) -> dict[str, int]:
    found: dict[str, int] = {}
    pending = [request.plan]
    while pending:
        node = pending.pop()
        if isinstance(node, Scan) and isinstance(node.source, ExtractSource):
            found[str(node.source.dataset_id)] = node.source.version
        for name in ("input", "left", "right"):
            if (child := getattr(node, name, None)) is not None:
                pending.append(child)
        pending.extend(getattr(node, "inputs", ()))
    return found


__all__ = ["ExecutorConfig", "QueryHandle", "QueryService", "logical_type"]
