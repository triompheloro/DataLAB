# SPDX-License-Identifier: AGPL-3.0-or-later
"""The engine under test (WP-S1): a pool of worker processes, each with its own DuckDB instance, a
memory limit and a spill directory (query-engine.md, "Executor"). Tasks come from one shared queue,
so the workers balance themselves. Disposable code, never imported by product code.
"""
# ruff: noqa: S608
# S608: the view is created over file names this spike generated itself.

import contextlib
import multiprocessing as mp
import os
import queue
import shutil
import signal
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa


@dataclass(frozen=True)
class EngineConfig:
    files: tuple[str, ...]
    processes: int = 4
    threads: int = 6  # DuckDB threads per process
    slots: int = 6  # queries a process runs at the same time (each in its own cursor)
    memory_limit: str = "1GB"  # per process
    operator_memory_limit: str | None = None  # per connection, "memory limit per query"
    temp_directory: str = ""
    max_temp_directory_size: str = "1GB"
    metadata_cache: bool = True

    def describe(self) -> dict[str, Any]:
        out = asdict(self)
        out["files"] = len(self.files)
        return out


def _open(config: EngineConfig) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect(":memory:")
    con.execute(f"SET threads = {config.threads}")
    con.execute(f"SET memory_limit = '{config.memory_limit}'")
    con.execute(f"SET temp_directory = '{config.temp_directory}'")
    con.execute(f"SET max_temp_directory_size = '{config.max_temp_directory_size}'")
    if config.operator_memory_limit:
        con.execute(f"SET operator_memory_limit = '{config.operator_memory_limit}'")
    if config.metadata_cache:
        con.execute("SET parquet_metadata_cache = true")
    listing = ", ".join("'" + name + "'" for name in config.files)
    con.execute(f"CREATE VIEW t AS SELECT * FROM read_parquet([{listing}])")
    return con


def _serve(config: EngineConfig, tasks: Any, results: Any, ready: Any) -> None:
    con = _open(config)
    cursors = [con.cursor() for _ in range(config.slots)]
    ready.put(mp.current_process().pid)

    def loop(cursor: duckdb.DuckDBPyConnection) -> None:
        while True:
            task = tasks.get()
            if task is None:
                tasks.put(None)
                return
            ident, sql = task
            started = time.perf_counter()
            try:
                table = cursor.sql(sql).to_arrow_table()
                sink = pa.BufferOutputStream()
                with pa.ipc.new_stream(sink, table.schema) as writer:
                    writer.write_table(table)
                payload: Any = (True, sink.getvalue().to_pybytes())
            except duckdb.Error as error:
                payload = (False, f"{type(error).__name__}: {error}")
            results.put((ident, payload, time.perf_counter() - started))

    pool = [threading.Thread(target=loop, args=(c,), daemon=True) for c in cursors]
    for thread in pool:
        thread.start()
    for thread in pool:
        thread.join()


class EngineError(Exception):
    """A query failed in the engine; the message is the engine's own."""


class Engine:
    def __init__(self, config: EngineConfig) -> None:
        self.config = config
        context = mp.get_context("spawn")
        self._tasks: Any = context.Queue()
        self._results: Any = context.Queue()
        ready: Any = context.Queue()
        self._workers = [
            context.Process(target=_serve, args=(config, self._tasks, self._results, ready))
            for _ in range(config.processes)
        ]
        for worker in self._workers:
            worker.start()
        self.pids = [ready.get(timeout=120) for _ in self._workers]
        self._pending: dict[int, tuple[threading.Event, list[Any]]] = {}
        self._lock = threading.Lock()
        self._next = 0
        self._closed = False
        self._collector = threading.Thread(target=self._collect, daemon=True)
        self._collector.start()

    def _collect(self) -> None:
        while not self._closed:
            try:
                ident, payload, seconds = self._results.get(timeout=0.2)
            except queue.Empty:
                continue
            with self._lock:
                event, slot = self._pending.pop(ident)
            slot.extend([payload, seconds])
            event.set()

    def execute(self, sql: str, timeout: float = 600.0) -> tuple[pa.Table, float]:
        """Run sql; return the Arrow result and the seconds the engine spent on it."""
        event = threading.Event()
        slot: list[Any] = []
        with self._lock:
            ident = self._next
            self._next += 1
            self._pending[ident] = (event, slot)
        self._tasks.put((ident, sql))
        if not event.wait(timeout):
            raise TimeoutError(sql)
        (ok, value), seconds = slot
        if not ok:
            raise EngineError(value)
        return pa.ipc.open_stream(value).read_all(), seconds

    def alive(self) -> int:
        return sum(1 for worker in self._workers if worker.is_alive())

    def close(self) -> None:
        self._closed = True
        self._tasks.put(None)
        for worker in self._workers:
            worker.join(timeout=20)
            if worker.is_alive():
                worker.kill()


class ResultCache:
    """Stand-in for the result cache of query-engine.md: Arrow IPC bytes by SQL text. Entries are
    serialised, so a hit pays for the decoding a real cache would pay (without the network)."""

    def __init__(self) -> None:
        self._entries: dict[str, bytes] = {}
        self.hits = 0
        self.misses = 0

    def get(self, key: str) -> pa.Table | None:
        data = self._entries.get(key)
        if data is None:
            self.misses += 1
            return None
        self.hits += 1
        return pa.ipc.open_stream(data).read_all()

    def put(self, key: str, table: pa.Table) -> None:
        sink = pa.BufferOutputStream()
        with pa.ipc.new_stream(sink, table.schema) as writer:
            writer.write_table(table)
        self._entries[key] = sink.getvalue().to_pybytes()


def read_status(pid: int) -> dict[str, int]:
    """VmRSS and VmHWM of a process, in bytes, from /proc."""
    out: dict[str, int] = {}
    try:
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            if line.startswith(("VmRSS:", "VmHWM:")):
                key, value = line.split(":")
                out[key] = int(value.split()[0]) * 1024
    except OSError:
        pass
    return out


DISK_FLOOR_BYTES = 4_100_000_000  # the spike must never leave less than 4 GB free on the disk


def directory_bytes(directory: Path) -> int:
    total = 0
    try:
        for entry in directory.iterdir():
            try:
                total += entry.stat().st_size
            except OSError:
                pass
    except OSError:
        pass
    return total


def sample_memory(
    pids: list[int], stop: threading.Event, sink: dict[str, int], temp_directory: Path | None = None
) -> Callable[[], None]:
    """Sample the workers' memory, the size of the spill directory, and guard the disk floor: when
    free space falls below the floor, the workers are killed and the run is marked."""

    def run() -> None:
        while not stop.is_set():
            if temp_directory is not None:
                spill = directory_bytes(temp_directory)
                sink["peak_spill_bytes"] = max(sink.get("peak_spill_bytes", 0), spill)
                if shutil.disk_usage(temp_directory).free < DISK_FLOOR_BYTES:
                    sink["disk_floor_abort"] = 1
                    for pid in pids:
                        with contextlib.suppress(OSError):
                            os.kill(pid, signal.SIGKILL)
            statuses = [read_status(pid) for pid in pids]
            rss = sum(s.get("VmRSS", 0) for s in statuses)
            sink["peak_rss_sum"] = max(sink.get("peak_rss_sum", 0), rss)
            sink["peak_hwm_sum"] = sum(s.get("VmHWM", 0) for s in statuses)
            sink["peak_hwm_max"] = max([s.get("VmHWM", 0) for s in statuses] + [0])
            stop.wait(0.1)

    return run
