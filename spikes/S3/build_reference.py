# SPDX-License-Identifier: AGPL-3.0-or-later
# ruff: noqa: E501
# Justification: E501 - prose reasons and SQL snippets stay on one line, so that a case reads as one statement
"""Writes reference.jsonl, the data file of the reference suite, from the oracle (never the compiler).

`python build_reference.py` rewrites it; `python build_reference.py --check` fails if it is stale.
"""

import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

from allcases import ALL
from oracle import load_model
from rls import SCENARIOS

PATH = Path(__file__).resolve().parent / "reference.jsonl"


def jsonable(value: Any) -> Any:
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, list | tuple):
        return [jsonable(v) for v in value]
    if isinstance(value, dict):
        return {k: jsonable(v) for k, v in value.items()}
    return value


def build() -> dict[str, Any]:
    model = load_model()
    cases = []
    for case in ALL:
        data = SCENARIOS[case.rls].secure(model) if case.rls else model
        cases.append(
            {
                "id": case.id,
                "kind": case.kind,
                "expression": case.expr,
                "dataset": case.dataset,
                "row_context": case.row,
                "group_by": case.group_by,
                "filters": case.filters,
                "rls": case.rls,
                "specification_gaps": case.gap.split(",") if case.gap else [],
                "reasoning": case.why,
                "expected": jsonable(case.expected(data)),
            }
        )
    return {"model": "spikes/S3/model", "cases": cases}


def text() -> str:
    """JSON Lines, one case per line: a change to the file reads as a change to one case."""
    lines = [json.dumps(c, ensure_ascii=False, separators=(",", ":")) for c in build()["cases"]]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    if "--check" in sys.argv:
        if PATH.read_text(encoding="utf-8") != text():
            sys.exit("reference.jsonl is stale: run build_reference.py")
    else:
        PATH.write_text(text(), encoding="utf-8")
