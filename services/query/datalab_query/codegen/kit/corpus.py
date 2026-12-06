# SPDX-License-Identifier: AGPL-3.0-or-later
"""The hand-edit corpus of spike S5 (docs/02-architecture/spikes/S5.md), run against the
production engine: 50 edits of generated code for each of six step shapes, labelled before any
matcher existed. The cases are the spike's; the harness is the engine's.

A case is the code a user could have typed after opening the code view of a step. Its label is
`match` (the code is an instance of the type, with `params`), `reject` (it is not: the step must
become a code step) or `either` (an equivalent rewrite outside the generated grammar: refusing
it is right, accepting it is right only with exactly `params`). Accepting a `reject`, or
accepting with other parameters, is a wrong acceptance: the form would show what the code does
not do."""

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Final

from datalab_query.codegen.context import Context
from datalab_query.codegen.engine import match
from datalab_query.codegen.errors import NoMatch
from datalab_query.codegen.kit.checks import same_parameters
from datalab_query.codegen.kit.python_types import IMPUTE, TRAIN
from datalab_query.codegen.kit.sql_types import FILTER, GROUP, JOIN, PIVOT
from datalab_query.planner.steptypes import StepType

# The spike's names for the shapes, and the fixture type that stands for each.
CORPUS_TYPES: Final[dict[str, StepType]] = {
    "rows.filter": FILTER,
    "reshape.group": GROUP,
    "combine.join": JOIN,
    "reshape.pivot": PIVOT,
    "ml.impute": IMPUTE,
    "ml.train": TRAIN,
}
CASES_PER_TYPE: Final = 50


def load(directory: Path, name: str) -> list[dict[str, Any]]:
    path = directory / f"{name}.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def context_of(case: Mapping[str, Any]) -> Context:
    """The case's context: the spike wrote `inputs` and `output` for SQL and `input` and
    `output` for Python."""
    found = case["context"]
    if "input" in found:
        return Context.of(found["input"], output=found["output"])
    return Context.of(*found["inputs"], output=found["output"])


def language_of(step: StepType) -> str:
    return step.language


def evaluate(case: Mapping[str, Any]) -> str:
    """`correct`, `wrongly_rejected` or `wrongly_accepted`; a crash is not a verdict, it
    propagates."""
    step = CORPUS_TYPES[case["type"]]
    expected = case["expected"]
    try:
        found = match(step, case["code"], context_of(case), language=language_of(step))
    except NoMatch:
        return "wrongly_rejected" if expected == "match" else "correct"
    if expected == "reject":
        return "wrongly_accepted"
    return "correct" if same_parameters(found, case["params"]) else "wrongly_accepted"
