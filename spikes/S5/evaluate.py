# SPDX-License-Identifier: AGPL-3.0-or-later
# ruff: noqa: E501
# Justification: E501 - the table rows are one format string each
"""Runs every technique over the corpus: counts per technique and step type, and the full list
of wrongly accepted cases. Writes results/corpus.jsonl and results/counts.txt."""

import collections
import json
import sys
from pathlib import Path
from typing import Any

from runner import TYPES, evaluate
from techniques import TECHNIQUES

RESULT = ("correct", "wrongly_rejected", "wrongly_accepted")


def collect() -> dict[str, Any]:
    out: dict[str, Any] = {}
    for name, matcher in TECHNIQUES.items():
        out[name] = {t: evaluate(matcher, t) for t in TYPES}
    return out


def counts(rows: list[dict[str, Any]]) -> dict[str, int]:
    tally = collections.Counter(r["result"] for r in rows)
    return {
        **{k: tally[k] for k in RESULT},
        "crash": sum(r["outcome"] == "crash" for r in rows),
        "either_accepted": sum(
            r["expected"] == "either" and r["outcome"] == "accept" for r in rows
        ),
    }


def table(results: dict[str, Any]) -> str:
    lines = [
        f"{'technique':18} {'step type':14} {'correct':>8} {'w.rejected':>11} {'w.accepted':>11} {'crash':>6}"
    ]
    for name, by_type in results.items():
        total: collections.Counter[str] = collections.Counter()
        for step_type, rows in by_type.items():
            c = counts(rows)
            total.update(c)
            lines.append(
                f"{name:18} {step_type:14} {c['correct']:8} {c['wrongly_rejected']:11} {c['wrongly_accepted']:11} {c['crash']:6}"
            )
        lines.append(
            f"{name:18} {'ALL':14} {total['correct']:8} {total['wrongly_rejected']:11} {total['wrongly_accepted']:11} {total['crash']:6}"
        )
    lines.append("")
    for name, by_type in results.items():
        for rows in by_type.values():
            for r in rows:
                if r["result"] == "wrongly_accepted":
                    lines.append(f"WRONGLY ACCEPTED {name} {r['id']} [{r['expected']}] {r['why']}")
    return "\n".join(lines)


def main() -> None:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "results")
    out.mkdir(exist_ok=True)
    results = collect()
    lines = [
        json.dumps({"technique": n, "step_type": t, **row}, sort_keys=True, ensure_ascii=False)
        for n, by_type in results.items()
        for t, rows in by_type.items()
        for row in rows
    ]
    (out / "corpus.jsonl").write_text("\n".join(lines) + "\n")
    text = table(results)
    (out / "counts.txt").write_text(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
