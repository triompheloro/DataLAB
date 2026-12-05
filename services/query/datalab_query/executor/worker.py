# SPDX-License-Identifier: AGPL-3.0-or-later
"""A query worker: one process, one DuckDB instance, one query at a time.

It talks to the service over a pipe. Messages in: ("run", query_id, plan_json, window,
batch_rows, credits), ("credit", query_id), ("cancel", query_id), ("stop",). Messages out:
("ready",), ("schema", ipc), ("batch", ipc), ("done", rows), ("error", kind, detail) with kind
one of memory, spill, cancelled, rejected, failed. A batch costs one credit; the service grants
one back each time the caller reads one, so a result nobody reads stops the worker.
A reader thread hears cancellations while the main thread runs the query, and interrupts the
engine; the connection stays usable afterwards.
"""

import os
import shutil
import threading
import time
from dataclasses import dataclass
from multiprocessing.connection import Connection
from pathlib import Path
from typing import Final, cast

import duckdb
from datalab_common.errors import DataLabError

from datalab_query.planner.plan import parse_plan
from datalab_query.sqlgen.relation import build, window

POLL_SECONDS: Final = 0.02
INTERRUPT_ATTEMPTS: Final = 200


@dataclass(frozen=True, slots=True)
class WorkerLimits:
    index: int
    storage_root: Path
    spill_path: Path
    threads: int
    memory_mb: int
    spill_mb: int


def classify(error: BaseException) -> str:
    """The cause of an engine failure, from its message (pyarrow wraps engine errors)."""
    text = str(error)
    if "Interrupted" in text or "INTERRUPT" in text:
        return "cancelled"
    if "max_temp_directory_size" in text or "offload" in text:
        return "spill"
    if "Out of Memory" in text:
        return "memory"
    if "Binder Error" in text or "Catalog Error" in text or "Conversion Error" in text:
        return "invalid"
    return "failed"


class _Inbox:
    """Commands from the service, read by a thread so that a cancellation is heard while the
    main thread runs a query and interrupts the engine."""

    def __init__(self, connection: Connection, engine: duckdb.DuckDBPyConnection) -> None:
        self.current: list[str] = []
        self.cancelled: set[str] = set()
        self.credits = threading.Semaphore(0)
        # Held while `current` changes and while the engine is interrupted, so that an interrupt
        # meant for one query never lands on the next one.
        self.lock = threading.Lock()
        self._commands: list[tuple[object, ...]] = []
        self._connection = connection
        self._engine = engine
        self._wake = threading.Condition()
        threading.Thread(target=self._read, daemon=True).start()

    def next(self) -> tuple[object, ...]:
        with self._wake:
            while not self._commands:
                self._wake.wait()
            return self._commands.pop(0)

    def _interrupt(self, query_id: str) -> None:
        # The interrupt may arrive before the engine starts the statement: repeat it until the
        # query is over. The service kills the worker if this does not help in time.
        for _ in range(INTERRUPT_ATTEMPTS):
            with self.lock:
                if not self.current or self.current[0] != query_id:
                    return
                self._engine.interrupt()
            time.sleep(POLL_SECONDS)

    def _read(self) -> None:
        while True:
            try:
                message = self._connection.recv()
            except EOFError, OSError:
                message = ("stop",)
            if message[0] == "credit":
                if self.current and self.current[0] == message[1]:
                    self.credits.release()
                continue
            if message[0] == "cancel":
                self.cancelled.add(message[1])
                threading.Thread(target=self._interrupt, args=(message[1],), daemon=True).start()
                continue
            with self._wake:
                self._commands.append(message)
                self._wake.notify()
            if message[0] == "stop":
                return


def main(connection: Connection, limits: WorkerLimits) -> None:
    spill = limits.spill_path / f"worker-{limits.index}-{os.getpid()}"
    spill.mkdir(parents=True, exist_ok=True)
    engine = duckdb.connect(
        ":memory:",
        config={
            "threads": limits.threads,
            "memory_limit": f"{limits.memory_mb}MB",
            "temp_directory": str(spill),
            "max_temp_directory_size": f"{limits.spill_mb}MB",
            "autoinstall_known_extensions": False,
            "autoload_known_extensions": False,
        },
    )
    # The engine may read the extract folder and its own spill folder, nothing else, and this
    # cannot be changed afterwards (defence in depth behind the plan's key checks).
    engine.execute("SET allowed_directories=?", [[str(limits.storage_root.resolve())]])
    engine.execute("SET enable_external_access=false")
    inbox = _Inbox(connection, engine)
    connection.send(("ready",))
    while (message := inbox.next())[0] != "stop":
        query_id, plan_json = str(message[1]), str(message[2])
        window_rows = cast("tuple[int, int] | None", message[3])
        batch_rows = cast("int", message[4])
        with inbox.lock:
            inbox.current[:] = [query_id]
            inbox.credits = threading.Semaphore(cast("int", message[5]))
        try:
            job = (plan_json, window_rows, batch_rows)
            _run(engine, connection, limits.storage_root, query_id, job, inbox)
        finally:
            with inbox.lock:
                inbox.current.clear()
            inbox.cancelled.discard(query_id)
            _settle(engine)
    shutil.rmtree(spill, ignore_errors=True)


def _settle(engine: duckdb.DuckDBPyConnection) -> None:
    """Clear an interrupt that landed after its query was over, so that it cannot hit the next
    query. No interrupt is sent once `current` is empty, so this ends in at most two tries."""
    for _ in range(3):
        try:
            engine.execute("select 1")
        except duckdb.Error:
            continue
        return


def _run(
    engine: duckdb.DuckDBPyConnection,
    connection: Connection,
    storage_root: Path,
    query_id: str,
    job: tuple[str, tuple[int, int] | None, int],
    inbox: _Inbox,
) -> None:
    cancelled = inbox.cancelled
    plan_json, window_rows, batch_rows = job
    try:
        if query_id in cancelled:
            connection.send(("error", "cancelled", ""))
            return
        relation = build(engine, parse_plan(plan_json), storage_root)
        if window_rows is not None:
            relation = window(relation, window_rows[0], window_rows[1])
        reader = relation.to_arrow_reader(batch_rows)
        connection.send(("schema", reader.schema.serialize().to_pybytes()))
        rows = 0
        for batch in reader:
            if query_id in cancelled:
                connection.send(("error", "cancelled", ""))
                return
            # One credit per batch: the service grants them as the caller reads, so a caller
            # that stops reading stops the worker here and not the service's memory.
            while not inbox.credits.acquire(timeout=POLL_SECONDS):
                if query_id in cancelled:
                    connection.send(("error", "cancelled", ""))
                    return
            connection.send(("batch", batch.serialize().to_pybytes()))
            rows += batch.num_rows
        connection.send(("done", rows))
    except DataLabError as error:
        connection.send(("error", "rejected", (type(error).__name__, str(error))))
    except Exception as error:
        kind = "cancelled" if query_id in cancelled else classify(error)
        if kind == "invalid":
            # A column or function the plan names does not exist: the plan is wrong, not the server.
            rejected = ("ValidationFailedError", "the plan does not fit the data")
            connection.send(("error", "rejected", rejected))
            return
        connection.send(("error", kind, type(error).__name__ if kind == "failed" else ""))
