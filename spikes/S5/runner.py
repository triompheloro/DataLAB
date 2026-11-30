# SPDX-License-Identifier: AGPL-3.0-or-later
"""Runs a technique over the corpus and classifies each case (correct, wrongly rejected,
wrongly accepted). A matcher that raises something other than NoMatch is counted as a crash."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import sqlglot
from common import NoMatch

CORPUS = Path(__file__).parent / "corpus"
TYPES = ["rows.filter", "reshape.group", "combine.join", "reshape.pivot", "ml.impute", "ml.train"]
Matcher = Callable[[str, str, dict[str, Any]], dict[str, Any]]


def load(step_type: str) -> list[dict[str, Any]]:
    return [json.loads(line) for line in (CORPUS / f"{step_type}.jsonl").read_text().splitlines()]


def same_params(a: Any, b: Any) -> bool:
    """Equal parameters; an int is not a float and a bool is not an int."""
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def run_one(matcher: Matcher, case: dict[str, Any]) -> tuple[str, Any, str]:
    """(outcome, params, note): outcome is accept, reject or crash."""
    try:
        return "accept", matcher(case["type"], case["code"], case["context"]), ""
    except NoMatch as refusal:
        return "reject", None, str(refusal)
    except (sqlglot.errors.SqlglotError, SyntaxError, ValueError, RecursionError) as error:
        return "reject", None, f"parse: {type(error).__name__}"
    except Exception as error:
        return "crash", None, f"{type(error).__name__}: {error}"


def classify(case: dict[str, Any], outcome: str, params: Any) -> str:
    """correct | wrongly_rejected | wrongly_accepted (a crash counts as a refusal)."""
    expected = case["expected"]
    if outcome != "accept":
        return "wrongly_rejected" if expected == "match" else "correct"
    if expected == "reject":
        return "wrongly_accepted"
    return "correct" if same_params(params, case["params"]) else "wrongly_accepted"


def evaluate(matcher: Matcher, step_type: str) -> list[dict[str, Any]]:
    rows = []
    for case in load(step_type):
        outcome, params, note = run_one(matcher, case)
        rows.append(
            {
                "id": case["id"],
                "category": case["category"],
                "why": case["why"],
                "expected": case["expected"],
                "outcome": outcome,
                "result": classify(case, outcome, params),
                "params": params,
                "expected_params": case["params"],
                "note": note,
                "code": case["code"],
            }
        )
    return rows
