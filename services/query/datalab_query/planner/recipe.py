# SPDX-License-Identifier: AGPL-3.0-or-later
"""Plan composition: the steps of a recipe become one relational plan (steps.md, "Plan building";
WP-M2-09; FR-PREP-047, FR-CODE-007).

Each enabled step's plan builder turns its parameters into a node over the plans of its inputs; a
disabled step passes its first input through; the recipe's inputs are scans the caller resolved.
The plan is built from parameters, the recipe's own and the code of a code step, never from data:
nothing here opens a file or a connection. A step whose plan is a `Materialise` node (a Python
step) is a cut: the recipe is then not fully pushable, and the cut's code and parameters are kept
for the sandbox. The number of steps and the size of the plan, written out, are bounded.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final

from datalab_common.errors import FieldProblem, ValidationFailedError

from datalab_query.guard import Relation
from datalab_query.planner.plan import Materialise, PlanNode
from datalab_query.planner.size import columns_of, plan_size
from datalab_query.planner.steptypes import PlanContext, StepRegistry, check_step

MAX_STEPS: Final = 200
MAX_PLAN_NODES: Final = 20_000
RECIPE_CODES: Final = frozenset(
    {
        "missing", "duplicate_id", "unknown_input", "several_inputs", "too_many_steps",
        "plan_too_large",
    }
)  # fmt: skip

SourceResolver = Callable[[Mapping[str, Any]], Relation]
DatasetResolver = Callable[[str], "Relation | None"]


@dataclass(frozen=True)
class PythonJob:
    """What a Python step hands to its sandbox: the recipe's parameters and the step's code.
    `index` is the step's place in the recipe, for reporting a failure on the step."""

    index: int
    code: str
    parameters: Mapping[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class Composed:
    plan: PlanNode
    # The columns the plan gives, None when a Python step makes them unknown.
    columns: tuple[str, ...] | None
    # The plan of every step, by id: what a preview of that step runs.
    step_plans: dict[str, PlanNode]
    # The cuts of the plan, by the id of their step.
    python_jobs: dict[str, PythonJob]

    @property
    def fully_pushable(self) -> bool:
        return not self.python_jobs


def _problem(path: str, code: str) -> FieldProblem:
    return FieldProblem(path, code, code)


def compose(
    registry: StepRegistry,
    steps: Sequence[Mapping[str, Any]],
    inputs: Mapping[str, Relation],
    *,
    resolver: DatasetResolver | None = None,
    recipe_parameters: Mapping[str, object] | None = None,
    source: SourceResolver | None = None,
) -> Composed:
    """The plan of `steps` over the recipe's `inputs`, by name. A step that is not valid, an input
    that names nothing, too many steps or a plan that grows too large is a
    `ValidationFailedError` naming each field of `/steps/<index>/…`; a dataset the user may not
    read, in a code step, is the resolver's `PermissionDeniedError`."""
    if not steps:
        raise ValidationFailedError(problems=(_problem("/steps", "missing"),))
    if len(steps) > MAX_STEPS:
        raise ValidationFailedError(problems=(_problem("/steps", "too_many_steps"),))
    checked, problems = _check(registry, steps)
    if problems:
        raise ValidationFailedError(problems=tuple(problems))
    return _Builder(registry, inputs, resolver, recipe_parameters or {}, source).build(checked)


def _check(
    registry: StepRegistry, steps: Sequence[Mapping[str, Any]]
) -> tuple[list[dict[str, Any]], list[FieldProblem]]:
    checked: list[dict[str, Any]] = []
    problems: list[FieldProblem] = []
    seen: set[str] = set()
    for index, step in enumerate(steps):
        path = f"/steps/{index}"
        migrated, found = check_step(
            registry, step, path, params=bool(step.get("enabled", True))
        )
        problems.extend(found)
        identifier = step.get("id")
        if isinstance(identifier, str):
            if identifier in seen:
                problems.append(_problem(f"{path}/id", "duplicate_id"))
            seen.add(identifier)
        checked.append(migrated)
    return checked, problems


class _Builder:
    def __init__(
        self,
        registry: StepRegistry,
        inputs: Mapping[str, Relation],
        resolver: DatasetResolver | None,
        parameters: Mapping[str, object],
        source: SourceResolver | None,
    ) -> None:
        self.registry = registry
        self.resolver = resolver
        self.parameters = parameters
        self.source = source
        # What a name refers to: the recipe's inputs, then the steps built so far.
        self.names: dict[str, Relation] = dict(inputs)
        self.memo: dict[int, int] = {}
        self.plans: dict[str, PlanNode] = {}
        self.jobs: dict[str, PythonJob] = {}

    def build(self, steps: list[dict[str, Any]]) -> Composed:
        last: Relation | None = None
        previous: Relation | None = None
        for index, step in enumerate(steps):
            path = f"/steps/{index}"
            related = self.related(step, index, previous)
            relation = self.step(step, index, related)
            if plan_size(relation.plan, self.memo) > MAX_PLAN_NODES:
                raise ValidationFailedError(problems=(_problem(path, "plan_too_large"),))
            self.plans[step["id"]] = relation.plan
            self.names[step["id"]] = relation
            if step.get("output"):
                self.names[step["output"]] = relation
            previous = last = relation
        assert last is not None  # noqa: S101 - there is at least one step
        return Composed(last.plan, last.columns, self.plans, self.jobs)

    def related(
        self, step: Mapping[str, Any], index: int, previous: Relation | None
    ) -> list[tuple[str, Relation]]:
        """The inputs of a step, each with the name it is known by in the step."""
        path = f"/steps/{index}/inputs"
        wanted = step.get("inputs") or []
        found: list[tuple[str, Relation]] = []
        problems: list[FieldProblem] = []
        if not wanted:
            if previous is not None:
                return [("input", previous)]
            if len(self.names) != 1:
                raise ValidationFailedError(problems=(_problem(path, "missing"),))
            return list(self.names.items())
        for position, reference in enumerate(wanted):
            relation = self.reference(reference)
            if relation is None:
                problems.append(_problem(f"{path}/{position}", "unknown_input"))
            else:
                found.append((reference if isinstance(reference, str) else "input", relation))
        if problems:
            raise ValidationFailedError(problems=tuple(problems))
        return found

    def reference(self, reference: object) -> Relation | None:
        if isinstance(reference, str):
            return self.names.get(reference)
        if isinstance(reference, dict) and self.source is not None:
            return self.source(reference)
        return None

    def step(
        self, step: Mapping[str, Any], index: int, related: list[tuple[str, Relation]]
    ) -> Relation:
        if step.get("enabled", True) is False:
            return related[0][1]
        definition = self.registry.types[step["type"]].definition
        own = related
        context = PlanContext(
            step_id=step["id"],
            index=index,
            code=step.get("code") if definition.takes_code else None,
            input_names=tuple(name for name, _ in own),
            input_columns=tuple(relation.columns for _, relation in own),
            recipe_parameters=self.parameters,
            resolver=self.resolver,
        )
        plans = [relation.plan for _, relation in own]
        try:
            plan = definition.plan(step["params"], plans, context)
        except ValidationFailedError as refused:
            raise ValidationFailedError(
                problems=tuple(
                    FieldProblem(
                        f"/steps/{index}{item.path}", item.code, item.message_key, item.position
                    )
                    for item in refused.problems
                )
            ) from None
        columns = columns_of(
            plan, {id(p): relation.columns for p, (_, relation) in zip(plans, own, strict=True)}
        )
        if isinstance(plan, Materialise) and definition.takes_code:
            self.jobs[step["id"]] = PythonJob(index, step["code"], self.parameters)
        return Relation(plan, columns)
