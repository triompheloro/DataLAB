# SPDX-License-Identifier: AGPL-3.0-or-later
"""The 20-user load driver of WP-S1. Each simulated user is a thread that loops over requests of a
scenario (closed loop, with an optional think time) against a pool of DuckDB worker processes.

  driver.py run   --data DIR --files K --scenario NAME ...   one measured run, JSON on stdout
  driver.py memory --data DIR --files K ...                  behaviour past the memory budget

Scenarios: aggregation, aggregation_rls, dashboard, window_offset, window_id, sort_filter,
sort_scroll, sort_filter_narrow, mix. A measured run is discarded and repeated when a CI job was
running at any time during it (the machine is shared with a CI runner).
"""
# ruff: noqa: S311
# S311: the random streams simulate users, they protect nothing.

import argparse
import json
import random
import statistics
import subprocess
import sys
import threading
import time
import zlib
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
from engine import Engine, EngineConfig, EngineError, ResultCache, sample_memory
from workload import SINGLE, dashboard_page

MIX = {  # relative frequency of the requests of a user in the mixed run
    "aggregation": 40,
    "dashboard": 10,
    "window_offset": 15,
    "window_id": 15,
    "sort_filter": 5,
    "sort_filter_narrow": 10,
    "sort_scroll": 5,
}
PAGES_IN_CACHE_RUN = 8  # distinct dashboard pages, or aggregation queries x 25, in the cache pool


SMOKE = {"on": False}  # a smoke run checks that the driver works; its figures mean nothing


def load_one_minute() -> float:
    return float(Path("/proc/loadavg").read_text().split()[0])


def ci_busy() -> bool:
    """A CI job is running."""
    if SMOKE["on"]:
        return False
    out = subprocess.run(
        ["/usr/bin/ps", "-eo", "comm"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return "Runner.Worker" in out


def machine_busy() -> bool:
    """Start condition of a run: no CI job and a one-minute load average below 2."""
    return ci_busy() or (not SMOKE["on"] and load_one_minute() >= 2.0)


def wait_for_idle_ci(poll: float = 15.0, limit: float = 3 * 3600) -> None:
    waited = 0.0
    while machine_busy():
        if waited > limit:
            raise RuntimeError("CI never became idle")
        time.sleep(poll)
        waited += poll


def percentile(values: list[float], p: float) -> float:
    if not values:
        return float("nan")
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round(p / 100 * len(ordered) + 0.5) - 1))
    return ordered[index]


class Run:
    def __init__(self, args: argparse.Namespace, engine: Engine, rows: int) -> None:
        self.args = args
        self.engine = engine
        self.rows = rows
        self.cache = ResultCache() if args.cache else None
        self.samples: dict[str, list[float]] = {}
        self.errors: dict[str, int] = {}
        self.messages: dict[str, int] = {}
        self.lock = threading.Lock()
        self.recording = False

    def query(self, sql: str) -> None:
        if self.cache is not None:
            if self.cache.get(sql) is not None:
                return
        table, _ = self.engine.execute(sql)
        if self.cache is not None:
            self.cache.put(sql, table)

    def request(self, scenario: str, rng: random.Random, pool: ThreadPoolExecutor) -> None:
        if self.args.cache:
            # With a cache the users replay a bounded set of requests, as they open the same
            # dashboards and the same views.
            rng = random.Random(
                rng.randrange(PAGES_IN_CACHE_RUN) + zlib.crc32(scenario.encode()) % 1000
            )
        started = time.perf_counter()
        try:
            if scenario == "dashboard":
                queries = dashboard_page(rng, self.rows)
                for future in [pool.submit(self.query, q) for q in queries]:
                    future.result()
            else:
                self.query(SINGLE[scenario](rng, self.rows))
        except EngineError as error:
            # A failed request is counted in the same window as the successful ones.
            if self.recording:
                key = str(error).splitlines()[0][:200]
                with self.lock:
                    self.messages[key] = self.messages.get(key, 0) + 1
                    self.errors[scenario] = self.errors.get(scenario, 0) + 1
            return
        elapsed = time.perf_counter() - started
        if self.recording:
            with self.lock:
                self.samples.setdefault(scenario, []).append(elapsed)

    def user(self, number: int, deadline: Callable[[], bool]) -> None:
        rng = random.Random(self.args.seed * 1000 + number)
        names = list(MIX) if self.args.scenario == "mix" else [self.args.scenario]
        weights = [MIX.get(n, 1) for n in names]
        with ThreadPoolExecutor(self.args.user_concurrency) as pool:
            while not deadline():
                scenario = rng.choices(names, weights)[0]
                self.request(scenario, rng, pool)
                if self.args.think:
                    time.sleep(rng.uniform(0.5, 1.5) * self.args.think)

    def play(self) -> float:
        stop_at = [float("inf")]
        threads = [
            threading.Thread(target=self.user, args=(n, lambda: time.monotonic() > stop_at[0]))
            for n in range(self.args.users)
        ]
        now = time.monotonic()
        stop_at[0] = now + self.args.warmup + self.args.duration
        for thread in threads:
            thread.start()
        time.sleep(self.args.warmup)
        self.recording = True
        began = time.monotonic()
        for thread in threads:
            thread.join()
        return time.monotonic() - began


def summarise(
    samples: dict[str, list[float]], failures: dict[str, int], seconds: float
) -> dict[str, Any]:
    """p95 of the requests that returned, the failure rate, and the p95 over all requests with a
    failed request counted as slower than any other (null when that p95 is itself a failure)."""
    out = {}
    for name in sorted(set(samples) | set(failures)):
        values = samples.get(name, [])
        failed = failures.get(name, 0)
        every = [*values, *([float("inf")] * failed)]
        p95_all = percentile(every, 95)
        if not values:
            out[name] = {"requests": 0, "failed": failed, "failure_rate": 1.0}
            continue
        out[name] = {
            "requests": len(values),
            "failed": failed,
            "failure_rate": round(failed / (failed + len(values)), 4),
            "p95_failures_counted_slow": None if p95_all == float("inf") else round(p95_all, 4),
            "per_second": round(len(values) / seconds, 2),
            "p50": round(statistics.median(values), 4),
            "p95": round(percentile(values, 95), 4),
            "p99": round(percentile(values, 99), 4),
            "max": round(max(values), 4),
        }
    return out


def data_files(directory: Path, count: int | None) -> tuple[list[str], int]:
    files = sorted(directory.glob("*.parquet"))
    if count:
        files = files[:count]
    rows = sum(pq.ParquetFile(f).metadata.num_rows for f in files)
    return [str(f) for f in files], rows


def config_from(args: argparse.Namespace, files: list[str]) -> EngineConfig:
    return EngineConfig(
        files=tuple(files),
        processes=args.procs,
        threads=args.threads,
        slots=args.slots,
        memory_limit=args.memory,
        operator_memory_limit=args.operator_memory,
        temp_directory=str(Path(args.data).resolve() / "tmp"),
        max_temp_directory_size=args.temp_cap,
    )


def measured_run(args: argparse.Namespace) -> dict[str, Any]:
    files, rows = data_files(Path(args.data), args.files)
    for attempt in range(1, 8):
        wait_for_idle_ci()
        engine = Engine(config_from(args, files))
        run = Run(args, engine, rows)
        seen_ci = threading.Event()
        stop = threading.Event()
        memory: dict[str, int] = {}
        watcher = threading.Thread(
            target=sample_memory(engine.pids, stop, memory, Path(engine.config.temp_directory))
        )
        guard = threading.Thread(target=_watch_ci, args=(stop, seen_ci))
        watcher.start()
        guard.start()
        load_before = Path("/proc/loadavg").read_text().split()[0]
        try:
            seconds = run.play()
        finally:
            stop.set()
            watcher.join()
            guard.join()
            alive = engine.alive()
            engine.close()
        if seen_ci.is_set():
            print(f"attempt {attempt}: CI started during the run, discarded", file=sys.stderr)
            continue
        cache = run.cache
        return {
            "scenario": args.scenario,
            "dataset_rows": rows,
            "users": args.users,
            "think_seconds": args.think,
            "user_concurrency": args.user_concurrency,
            "cache": bool(args.cache),
            "cache_hit_ratio": (
                round(cache.hits / max(1, cache.hits + cache.misses), 4) if cache else None
            ),
            "engine": engine.config.describe(),
            "seconds": round(seconds, 1),
            "results": summarise(run.samples, run.errors, seconds),
            "errors": run.errors,
            "error_messages": run.messages,
            "workers_alive_at_end": alive,
            "peak_rss_sum_mb": round(memory.get("peak_rss_sum", 0) / 2**20),
            "peak_hwm_max_process_mb": round(memory.get("peak_hwm_max", 0) / 2**20),
            "peak_spill_directory_mb": round(memory.get("peak_spill_bytes", 0) / 2**20),
            "aborted_for_disk_floor": bool(memory.get("disk_floor_abort")),
            "load_average_before": load_before,
            "ci_idle_and_load_below_2": not SMOKE["on"],
            "attempts": attempt,
        }
    raise RuntimeError("no run without CI interference")


def _watch_ci(stop: threading.Event, seen: threading.Event) -> None:
    while not stop.is_set():
        if ci_busy():
            seen.set()
        stop.wait(1.0)


HEAVY = {
    "group_by_two_high_cardinalities": (
        "SELECT count(*), sum(s) FROM (SELECT customer_id, product, sum(amount) s FROM t "
        "GROUP BY customer_id, product)"
    ),
    "window_sort_of_the_whole_table": (
        "SELECT count(*) FROM (SELECT id, row_number() OVER (ORDER BY amount, id) r FROM t) "
        "WHERE r % 1000003 = 0"
    ),
    "full_sort_all_columns": (
        "SELECT count(*), sum(id) FROM (SELECT * FROM t ORDER BY comment, id OFFSET 5)"
    ),
    "group_by_one_high_cardinality": (
        "SELECT count(*), sum(s) FROM (SELECT customer_id, sum(amount) s, count(*) c FROM t "
        "GROUP BY customer_id)"
    ),
}


def memory_budget(args: argparse.Namespace) -> list[dict[str, Any]]:
    """Run each heavy query in a worker with a small memory limit. Report: success with spilling,
    or the engine's error; then check that the worker lives and still answers."""
    files, rows = data_files(Path(args.data), args.files)
    out = []
    for temp_cap in args.temp_caps:
        for limit in args.limits:
            for name, sql in HEAVY.items():
                wait_for_idle_ci()
                config = EngineConfig(
                    files=tuple(files),
                    processes=1,
                    threads=args.threads,
                    slots=1,
                    memory_limit=limit,
                    temp_directory=str(Path(args.data).resolve() / "tmp"),
                    max_temp_directory_size=temp_cap,
                )
                engine = Engine(config)
                stop = threading.Event()
                memory: dict[str, int] = {}
                watcher = threading.Thread(
                    target=sample_memory(engine.pids, stop, memory, Path(config.temp_directory))
                )
                watcher.start()
                started = time.perf_counter()
                try:
                    table, _ = engine.execute(sql, timeout=900)
                    outcome = f"ok {table.to_pylist()[0]}"
                except EngineError as error:
                    outcome = str(error).splitlines()[0][:240]
                elapsed = time.perf_counter() - started
                stop.set()
                watcher.join()
                try:
                    follow, _ = engine.execute("SELECT count(*) FROM t WHERE country = 'C01'")
                    still = bool(follow.num_rows)
                except EngineError, TimeoutError:
                    still = False
                out.append(
                    {
                        "query": name,
                        "memory_limit": limit,
                        "max_temp_directory_size": temp_cap,
                        "dataset_rows": rows,
                        "seconds": round(elapsed, 2),
                        "outcome": outcome,
                        "peak_rss_mb": round(memory.get("peak_hwm_max", 0) / 2**20),
                        "worker_alive_and_answers": still and engine.alive() == 1,
                    }
                )
                print(json.dumps(out[-1]), file=sys.stderr, flush=True)
                engine.close()
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("run", "memory"):
        p = sub.add_parser(name)
        p.add_argument("--data", required=True)
        p.add_argument("--files", type=int, default=0, help="first K files; 0 = all")
        p.add_argument("--threads", type=int, default=6)
    run = sub.choices["run"]
    run.add_argument("--scenario", required=True, choices=[*SINGLE, "dashboard", "mix"])
    run.add_argument("--procs", type=int, default=4)
    run.add_argument("--slots", type=int, default=6)
    run.add_argument("--memory", default="1500MB", help="memory_limit of each process")
    run.add_argument("--operator-memory", default=None)
    run.add_argument("--temp-cap", default="1GB")
    run.add_argument("--users", type=int, default=20)
    run.add_argument("--user-concurrency", type=int, default=4)
    run.add_argument("--think", type=float, default=0.0)
    run.add_argument("--duration", type=float, default=60.0)
    run.add_argument("--warmup", type=float, default=10.0)
    run.add_argument("--cache", action="store_true")
    run.add_argument("--seed", type=int, default=1)
    mem = sub.choices["memory"]
    mem.add_argument("--limits", nargs="+", default=["512MB", "2GB"])
    mem.add_argument("--temp-caps", nargs="+", default=["300MB", "0MB"])
    for p in sub.choices.values():
        p.add_argument("--smoke", action="store_true")
    args = parser.parse_args()
    SMOKE["on"] = args.smoke
    result = measured_run(args) if args.command == "run" else memory_budget(args)
    print(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
