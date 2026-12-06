# SPDX-License-Identifier: AGPL-3.0-or-later
"""`code.python` in a recipe: the body of `def transform(df, params):`, run in a task sandbox on
the secured result of the steps before it (steps.md, "Code steps"; FR-PREP-047, FR-CODE-007).

The plan is cut here with a `Materialise` node: the query service writes the input as Parquet, the
sandbox returns a dataframe as Parquet and the plan goes on from that file. The recipe is then not
fully pushable. A step with several inputs is not supported in R1 (join first)."""

from collections.abc import Mapping, Sequence
from typing import Any

from datalab_common.errors import FieldProblem, ValidationFailedError
from datalab_query.planner.plan import Materialise, PlanNode
from datalab_query.planner.steptypes import PlanContext, Problem, StepType


def validate(params: Mapping[str, Any]) -> list[Problem]:
    return []


def plan(params: Mapping[str, Any], inputs: Sequence[PlanNode], context: PlanContext) -> PlanNode:
    if len(inputs) != 1:
        raise ValidationFailedError(
            problems=(FieldProblem("/inputs", "several_inputs", "several_inputs"),)
        )
    return Materialise(input=inputs[0], purpose=context.step_id)


STEP = StepType(
    type="code.python",
    version=1,
    language="python",
    targets=("recipe",),
    category="code",
    params_schema={
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "properties": {},
        "additionalProperties": False,
    },
    form=({"control": "code", "param": "code", "language": "python"},),
    requirements=("FR-PREP-047", "FR-CODE-004", "FR-CODE-007"),
    validate=validate,
    plan=plan,
    takes_code=True,
)
