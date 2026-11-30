# SPDX-License-Identifier: AGPL-3.0-or-later
"""Print the tables of the S1 report from results/*.json. Usage: tables.py"""

import json
from pathlib import Path

RESULTS = Path(__file__).parent / "results"
SCENARIOS = [
    "aggregation",
    "dashboard",
    "window_offset",
    "window_id",
    "sort_filter",
    "sort_filter_narrow",
    "sort_scroll",
]


def load(name: str) -> dict | None:
    path = RESULTS / f"{name}.json"
    return json.loads(path.read_text()) if path.exists() else None


def cell(run: dict | None, scenario: str) -> str:
    if run is None:
        return "-"
    entry = run["results"].get(scenario)
    errors = run["errors"].get(scenario, 0)
    if entry is None:
        return f"all failed ({errors})" if errors else "-"
    mark = f" ({errors} errors)" if errors else ""
    return f"{entry['p95']:.3f}{mark}"


def sizes() -> None:
    print("| scenario | " + " | ".join(f"{n * 5}M" for n in (1, 2, 3, 4, 6)) + " |")
    print("|---|---|---|---|---|---|")
    for s in SCENARIOS:
        row = [cell(load(f"size-{n}x5M-{s}"), s) for n in (1, 2, 3, 4, 6)]
        print(f"| {s} | " + " | ".join(row) + " |")


def detail(prefix: str, names: list[str]) -> None:
    print("| run | scenario | requests | per s | p50 | p95 | p99 | max | errors | peak RSS MB |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for name in names:
        run = load(f"{prefix}{name}")
        if run is None:
            continue
        for s, e in run["results"].items():
            print(
                f"| {name} | {s} | {e['requests']} | {e['per_second']} | {e['p50']} "
                f"| {e['p95']} | {e['p99']} | {e['max']} | {run['errors'].get(s, 0)} "
                f"| {run['peak_rss_sum_mb']} |"
            )


if __name__ == "__main__":
    sizes()
