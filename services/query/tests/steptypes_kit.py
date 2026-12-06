# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fixture step types for the tests of the step framework (WP-M2-09): written as directories the
loader discovers, and built in code for the tests of plan composition. They are test material
only: the real step types are WP-M2-10 to -12."""

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from datalab_query.planner.plan import (
    Column,
    Compare,
    Limit,
    Literal,
    PlanNode,
    Project,
    ProjectItem,
    Sort,
    SortKey,
)
from datalab_query.planner.plan import Filter as FilterNode
from datalab_query.planner.steptypes import (
    PlanContext,
    Problem,
    StepRegistry,
    StepType,
    loaded,
)

SCHEMA_KEEP: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "properties": {
        "columns": {
            "type": "array",
            "minItems": 1,
            "items": {"type": "string", "minLength": 1},
        },
        "mode": {"enum": ["keep", "drop"], "default": "keep"},
    },
    "required": ["columns"],
    "additionalProperties": False,
}

MODULE = """
# SPDX-License-Identifier: AGPL-3.0-or-later
from datalab_query.planner.plan import Column, Project, ProjectItem
from datalab_query.planner.steptypes import Problem, StepType


def validate(params):
    names = list(params["columns"])
    if len(set(names)) != len(names):
        return [Problem("/params/columns", "not_distinct")]
    return []


def plan(params, inputs, context):
    items = tuple(ProjectItem(expression=Column(name=n), alias=n) for n in params["columns"])
    return Project(input=inputs[0], items=items)


STEP = StepType(
    type=@TYPE@,
    version=@VERSION@,
    language=@LANGUAGE@,
    targets=@TARGETS@,
    category="columns",
    params_schema=@SCHEMA@,
    form=@FORM@,
    requirements=("FR-PREP-040",),
    validate=@VALIDATE@,
    plan=@PLAN@,
    migrations=@MIGRATIONS@,
)
"""

DEFAULTS: dict[str, str] = {
    "TYPE": '"fixture.keep"',
    "VERSION": "2",
    "LANGUAGE": '"sql"',
    "TARGETS": '("recipe", "notebook")',
    "SCHEMA": repr(SCHEMA_KEEP),
    "FORM": '({"control": "columns_picker", "param": "columns", "columns_from": "input"},)',
    "VALIDATE": "validate",
    "PLAN": "plan",
    "MIGRATIONS": "{1: lambda p: {**p, 'mode': 'keep'}}",
}
TRANSLATIONS: dict[str, dict[str, str]] = {
    "en": {"title": "Keep columns", "summary": "Keep {columns}"},
    "fr": {"title": "Garder des colonnes", "summary": "Garder {columns}"},
}


def write_type(
    root: Path,
    directory: str = "fixture_keep",
    *,
    language_folder: str = "sql",
    translations: Mapping[str, Mapping[str, str]] | None = None,
    module: str | None = None,
    **overrides: str,
) -> Path:
    """One step type directory under `root/<language folder>/`, valid unless `overrides` (the
    source text of the named constants of the module template) or `module` say otherwise."""
    folder = root / language_folder / directory
    folder.mkdir(parents=True)
    source = MODULE if module is None else module
    for name, text in {**DEFAULTS, **overrides}.items():
        source = source.replace(f"@{name}@", text)
    (folder / "__init__.py").write_text(source)
    texts = TRANSLATIONS if translations is None else translations
    if texts:
        (folder / "translations").mkdir()
        for language, entries in texts.items():
            (folder / "translations" / f"{language}.json").write_text(json.dumps(entries))
    return folder


# --- Types built in code, for plan composition -----------------------------------------------


def _filter_plan(params: Mapping[str, Any], inputs: Sequence[PlanNode], _: PlanContext) -> PlanNode:
    predicate = Compare(
        op="eq", left=Column(name=params["column"]), right=Literal(value=params["equals"])
    )
    return FilterNode(input=inputs[0], predicate=predicate)


def _project_plan(
    params: Mapping[str, Any], inputs: Sequence[PlanNode], _: PlanContext
) -> PlanNode:
    items = tuple(ProjectItem(expression=Column(name=n), alias=n) for n in params["columns"])
    return Project(input=inputs[0], items=items)


def _sort_plan(params: Mapping[str, Any], inputs: Sequence[PlanNode], _: PlanContext) -> PlanNode:
    key = SortKey(expression=Column(name=params["column"]), descending=params["descending"])
    return Sort(input=inputs[0], keys=(key,))


def _limit_plan(params: Mapping[str, Any], inputs: Sequence[PlanNode], _: PlanContext) -> PlanNode:
    return Limit(input=inputs[0], count=params["count"])


def _nothing(_: Mapping[str, Any]) -> list[Problem]:
    return []


def fixture_type(
    name: str,
    schema: dict[str, Any],
    plan: Any,
) -> StepType:
    return StepType(
        type=name,
        version=1,
        language="sql",
        targets=("recipe", "notebook"),
        category="fixture",
        params_schema={"$schema": "https://json-schema.org/draft/2020-12/schema", **schema},
        form=(),
        requirements=("FR-CODE-007",),
        validate=_nothing,
        plan=plan,
    )


def _object(**properties: Any) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


FIXTURE_TYPES = (
    fixture_type(
        "fixture.filter",
        _object(column={"type": "string"}, equals={"type": ["integer", "string"]}),
        _filter_plan,
    ),
    fixture_type(
        "fixture.project",
        _object(columns={"type": "array", "items": {"type": "string"}, "minItems": 1}),
        _project_plan,
    ),
    fixture_type(
        "fixture.sort",
        _object(column={"type": "string"}, descending={"type": "boolean"}),
        _sort_plan,
    ),
    fixture_type("fixture.limit", _object(count={"type": "integer", "minimum": 0}), _limit_plan),
)


def registry_with_fixtures(*extra: StepType) -> StepRegistry:
    """The fixture types, and any others, as a registry; the code step types come from the real
    directories."""
    from datalab_query.planner.steptypes import load

    found = load(Path(__file__).resolve().parents[3] / "steps")
    types = dict(found.types)
    for definition in (*FIXTURE_TYPES, *extra):
        names = {"en": definition.type, "fr": definition.type}
        types[definition.type] = loaded(definition, names, names)
    return StepRegistry(types=types)
