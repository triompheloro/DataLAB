# SPDX-License-Identifier: AGPL-3.0-or-later
"""`code.sql`: one SELECT over the inputs of the step, through the user SQL guard
(steps.md, "Code steps"; FR-PREP-047, FR-CODE-007). The statement is the step's `code`; it has no
parameters of its own."""

from collections.abc import Mapping, Sequence
from typing import Any

from datalab_query.guard import Relation, convert_step
from datalab_query.planner.plan import PlanNode
from datalab_query.planner.steptypes import PlanContext, Problem, StepType


def validate(params: Mapping[str, Any]) -> list[Problem]:
    return []


def plan(params: Mapping[str, Any], inputs: Sequence[PlanNode], context: PlanContext) -> PlanNode:
    """`{input}` is the first input, `{name}` the input of that name."""
    named: dict[str, Relation] = {}
    for name, node, columns in zip(context.input_names, inputs, context.input_columns, strict=True):
        named[name] = Relation(node, columns)
    # Set last: `{input}` is the first input, even when another input is called "input".
    named["input"] = Relation(inputs[0], context.input_columns[0])
    assert context.code is not None  # noqa: S101 - a code step always carries its code
    return convert_step(context.code, named, context.resolver or (lambda name: None)).plan


STEP = StepType(
    type="code.sql",
    version=1,
    language="sql",
    targets=("recipe",),
    category="code",
    params_schema={
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "properties": {},
        "additionalProperties": False,
    },
    form=({"control": "code", "param": "code", "language": "sql"},),
    requirements=("FR-PREP-047", "FR-CODE-004", "FR-CODE-007"),
    validate=validate,
    plan=plan,
    takes_code=True,
)
