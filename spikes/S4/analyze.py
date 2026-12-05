# SPDX-License-Identifier: AGPL-3.0-or-later
"""Spike S4: tables of the report from results/*.jsonl. Median, minimum, maximum, n."""
import json
import pathlib
import statistics
import sys

R = pathlib.Path(__file__).resolve().parent / "results"


def load(name):
    return [json.loads(x) for x in (R / f"{name}.jsonl").read_text().splitlines()]


def get(rec, path):
    cur = rec
    for p in path.split("."):
        if cur is None:
            return None
        cur = cur.get(p)
    return cur


def table(name, path, label, *, base="host", unit="s", digits=2):
    rows = load(name)
    variants = list(dict.fromkeys(r["variant"] for r in rows))
    stats = {}
    for var in variants:
        xs = [get(r, path) for r in rows if r["variant"] == var and r["returncode"] == 0]
        failed = sum(1 for r in rows if r["variant"] == var and r["returncode"] != 0)
        xs = [x for x in xs if x is not None]
        stats[var] = (xs, failed)
    b = statistics.median(stats[base][0]) if base in stats and stats[base][0] else None
    print(f"\n{name} / {label} ({unit})")
    print("| variant | n | failed | median | min | max | vs host |")
    print("|---|--:|--:|--:|--:|--:|--:|")
    for var, (xs, failed) in stats.items():
        if not xs:
            print(f"| {var} | 0 | {failed} | - | - | - | - |")
            continue
        m = statistics.median(xs)
        rel = f"{m / b:.3f}" if b else "-"
        print(f"| {var} | {len(xs)} | {failed} | {m:.{digits}f} | {min(xs):.{digits}f} | {max(xs):.{digits}f} | {rel} |")


if __name__ == "__main__":
    for spec in sys.argv[1:]:
        name, path, label = spec.split(":", 2)
        table(name, path, label)
