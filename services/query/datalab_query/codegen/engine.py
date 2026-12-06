# SPDX-License-Identifier: AGPL-3.0-or-later
"""Generating code from the parameters of a step and matching edited code back to them
(steps.md, "Generation and matching"; ADR-0009; WP-M2-24; FR-CODE-001 to -003, -005, -006).

A step type gives, per target, a generator `(params, context) -> code` and a matcher
`(code, context) -> params` that raises `NoMatch`. The engine adds what must hold for every type:

- generation validates the parameters (schema, then the type's invariants), calls the generator
  and makes the text final: the same parameters and context give the same bytes;
- matching goes in three steps in order. The tree matcher reads candidate parameters; they are
  validated; the code generated from them is compared with the edited code by canonical form. For
  SQL the engine's own parser must also accept the edited code. Any failure is `NoMatch`, so a
  form never shows what the code does not do.

Nothing here runs a text. SQL is parsed (SQLGlot, and the engine's parser on a locked connection),
Python is parsed by `ast`; user code runs only in a sandbox.
"""

import copy
import math
from collections.abc import Callable, Mapping
from typing import Any, Final

from datalab_common.errors import FieldProblem, ValidationFailedError

from datalab_query.codegen import pykit, sqlkit
from datalab_query.codegen.context import Context
from datalab_query.codegen.errors import NoMatch
from datalab_query.guard.parse_gate import EngineRejectedError, check_engine_parses
from datalab_query.planner.steptypes import Problem, StepRegistry, StepType, schema_problems

LANGUAGES: Final = ("sql", "python")
# The targets whose code is in each language, in the order they are looked for.
_TARGETS: Final = {"sql": ("recipe",), "python": ("notebook", "pipeline")}
# A matcher that crashes on code it was not written for refuses it: it must never show a form.
_READING_ERRORS: Final = (
    KeyError,
    TypeError,
    ValueError,
    IndexError,
    AttributeError,
    RecursionError,
)


class UnsupportedLanguageError(ValueError):
    """The step type has no generator (or matcher) for the language."""


def _hook(table: Mapping[str, Callable[..., Any]], language: str) -> Callable[..., Any]:
    if language not in LANGUAGES:
        raise UnsupportedLanguageError(language)
    for target in _TARGETS[language]:
        if target in table:
            return table[target]
    raise UnsupportedLanguageError(language)


def supports(step: StepType, language: str) -> bool:
    """Whether the type generates and matches code in the language."""
    try:
        _hook(step.generators, language)
        _hook(step.matchers, language)
    except UnsupportedLanguageError:
        return False
    return True


def check_parameters(step: StepType, params: Mapping[str, Any]) -> None:
    """Raise `ValidationFailedError`, naming each field (`/params/columns/0`), when the parameters
    break the schema or an invariant of the type."""
    problems = schema_problems(step.params_schema, params, "/params")
    problems += _not_finite(params, "/params")
    if not problems:
        try:
            invariants = list(step.validate(params))
        except Exception:  # a validator that fails refuses the parameters rather than accepting
            invariants = [Problem("/params", "invalid_value")]
        problems = [FieldProblem(item.path, item.code, item.code) for item in invariants]
    if problems:
        raise ValidationFailedError(problems=tuple(problems))


def _not_finite(node: Any, path: str) -> list[FieldProblem]:
    """A number that is not finite (NaN, Infinity) has no text in SQL or Python: JSON as Python
    reads it allows them, so they are refused as parameters."""
    if isinstance(node, float):
        return [] if math.isfinite(node) else [FieldProblem(path, "invalid_value", "invalid_value")]
    if isinstance(node, Mapping):
        items = [(f"{path}/{key}", value) for key, value in node.items()]
    elif isinstance(node, list):
        items = [(f"{path}/{index}", value) for index, value in enumerate(node)]
    else:
        return []
    found: list[FieldProblem] = []
    for place, value in items:
        found += _not_finite(value, place)
    return found[:50]


def generate(
    step: StepType, params: Mapping[str, Any], context: Context, *, language: str = "sql"
) -> str:
    """The code of the step for the language, deterministic and readable: one operation per
    statement, the names as typed, no internal identifier."""
    generator = _hook(step.generators, language)
    check_parameters(step, params)
    code = generator(copy.deepcopy(dict(params)), context)
    return sqlkit.finish(code) if language == "sql" else pykit.finish(code)


def _canonical(language: str, code: str, context: Context) -> Any:
    return sqlkit.canonical(code, context) if language == "sql" else pykit.canonical(code, context)


def precheck(code: str, context: Context, *, language: str) -> None:
    """What every type needs of the code before its matcher reads it, done once per code: for SQL
    the engine's parser accepts it as one SELECT and SQLGlot reads it. Raises `NoMatch`."""
    if language != "sql":
        return
    try:
        check_engine_parses(code, dict(sqlkit.placeholders(context)))
    except EngineRejectedError as rejected:
        raise NoMatch("engine_rejected_" + rejected.reason.removeprefix("sql_")) from None
    sqlkit.parse_select(code, context)


def match(
    step: StepType,
    code: str,
    context: Context,
    *,
    language: str = "sql",
    prechecked: bool = False,
) -> dict[str, Any]:
    """The parameters the code stands for, or `NoMatch` with the reason. The parameters returned
    are valid and generate code with the canonical form of `code`. `prechecked` says that
    `precheck` already passed for this code."""
    matcher = _hook(step.matchers, language)
    _hook(step.generators, language)
    if not prechecked:
        precheck(code, context, language=language)
    try:
        found = matcher(code, context)
        params = dict(found)
        check_parameters(step, params)
        regenerated = generate(step, params, context, language=language)
        same = _canonical(language, code, context) == _canonical(language, regenerated, context)
    except NoMatch:
        raise
    except ValidationFailedError:
        raise NoMatch("invalid_parameters") from None
    except _READING_ERRORS:
        raise NoMatch("unreadable") from None
    if not same:
        raise NoMatch("differs_from_generated")
    return params


def closest_type(
    registry: StepRegistry,
    code: str,
    context: Context,
    *,
    language: str,
    excluding: str,
    prechecked: bool = False,
) -> str | None:
    """Another step type that the code is an instance of, by name order, when there is one."""
    if not prechecked:
        try:
            precheck(code, context, language=language)
        except NoMatch:
            return None
    for name in sorted(registry.types):
        definition = registry.types[name].definition
        if name == excluding or definition.takes_code or not supports(definition, language):
            continue
        try:
            match(definition, code, context, language=language, prechecked=True)
        except NoMatch:
            continue
        return name
    return None


def match_with_closest(
    registry: StepRegistry, step: StepType, code: str, context: Context, *, language: str = "sql"
) -> dict[str, Any]:
    """`match`, and on a refusal the refusal carries the closest other type."""
    precheck(code, context, language=language)
    try:
        return match(step, code, context, language=language, prechecked=True)
    except NoMatch as refused:
        other = closest_type(
            registry, code, context, language=language, excluding=step.type, prechecked=True
        )
        raise NoMatch(refused.reason, other) from None
