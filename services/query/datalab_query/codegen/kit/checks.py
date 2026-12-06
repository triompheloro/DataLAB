# SPDX-License-Identifier: AGPL-3.0-or-later
# ruff: noqa: S311
# Justification: S311 - seeded pseudo-random mutations for a test; nothing here is a secret
"""The shared test kit of the step types (steps.md, "Generation and matching"; WP-M2-24;
FR-CODE-001 to -003, -005, -006): every step type's tests call these, so that every type is held
to the same four properties.

- `round_trip`: `match(generate(p)) == p` for the parameter sets given (random, seeded, valid);
- `determinism`: the same parameters and context give identical bytes, whatever the order of
  keys or the copy of the parameters;
- `equivalence`: the generated SQL and the plan node give the same columns and rows on DuckDB;
- `mutation`: code changed at the level of tokens is never accepted when it changes the result.

A failure is an `AssertionError` that names the parameters or the code.
"""

import copy
import json
import random
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from datalab_common.errors import ValidationFailedError

from datalab_query.codegen.context import Context
from datalab_query.codegen.engine import generate, match
from datalab_query.codegen.errors import NoMatch
from datalab_query.codegen.kit.data import Tables
from datalab_query.planner.steptypes import PlanContext, StepType

LEX: Final = re.compile(
    r"""'(?:[^']|'')*'|"(?:[^"]|"")*"|\{\w+\}|\d+\.?\d*(?:[eE][+-]?\d+)?|\w+|<>|>=|<=|!=|[^\s\w]"""
)
POOL: Final = {
    "sql": [
        "AND", "OR", "NOT", "(", ")", "*", "1", "0", "NULL", "DISTINCT", "DESC", "LIMIT", "BY",
        "WHERE", ",", "=", "<", "+",
    ],
    "python": ["not", "and", "(", ")", "[", "]", ",", "=", "0", "1", "None", "True", "**", "."],
}  # fmt: skip
KEYWORDS: Final = {
    "SELECT", "FROM", "WHERE", "GROUP", "BY", "AND", "OR", "IN", "IS", "NULL", "NOT", "AS", "ON",
    "JOIN", "LEFT", "RIGHT", "FULL", "INNER", "CASE", "WHEN", "THEN", "END", "SUM", "AVG", "MIN",
    "MAX", "COUNT", "DISTINCT",
}  # fmt: skip


def same_parameters(left: Any, right: Any) -> bool:
    """Equal parameters, where an integer is not a decimal number and a boolean is not an
    integer (Python's `1 == 1.0 == True` would hide a round trip that changes the type)."""
    return json.dumps(left, sort_keys=True) == json.dumps(right, sort_keys=True)


def round_trip(
    step: StepType,
    sets: Sequence[Mapping[str, Any]],
    context: Context,
    *,
    language: str = "sql",
) -> None:
    """`match(generate(p)) == p` for every parameter set."""
    assert sets, "no parameter set to test"  # noqa: S101 - a check of the kit
    for params in sets:
        code = generate(step, params, context, language=language)
        try:
            found = match(step, code, context, language=language)
        except NoMatch as refused:
            raise AssertionError(
                f"{step.type}: {params!r} is refused ({refused.reason})\n{code}"
            ) from None
        assert same_parameters(found, params), f"{step.type}: {params!r} became {found!r}\n{code}"  # noqa: S101


def determinism(
    step: StepType,
    sets: Sequence[Mapping[str, Any]],
    context: Context,
    *,
    language: str = "sql",
) -> None:
    """The same parameters and context, copied and with the keys in another order, give the same
    bytes, and the code has no line-end or trailing-space variation."""
    for params in sets:
        first = generate(step, params, context, language=language)
        copied = json.loads(json.dumps(params))
        reordered = json.loads(json.dumps(params, sort_keys=True))
        for other in (params, copied, reordered):
            assert generate(step, other, context, language=language) == first  # noqa: S101
        assert "\r" not in first and first == first.strip("\n")  # noqa: S101
        assert all(line == line.rstrip() for line in first.split("\n"))  # noqa: S101


def equivalence(
    step: StepType, sets: Sequence[Mapping[str, Any]], context: Context, tables: Tables
) -> None:
    """The generated SQL and the plan node of the type give the same columns and rows."""
    plan_context = PlanContext(
        step_id="s_aaaaaa",
        index=0,
        input_names=context.names,
        input_columns=(None,) * len(context.names),
    )
    for params in sets:
        code = generate(step, params, context)
        node = step.plan(params, [tables.scan(name) for name in context.names], plan_context)
        from_sql, from_plan = tables.sql(code, context), tables.plan(node)
        assert from_sql == from_plan, f"{step.type}: {params!r}\n{code}"  # noqa: S101


@dataclass(frozen=True, slots=True)
class Mutant:
    code: str
    params: Mapping[str, Any]


def _swap(
    pieces: list[str], gaps: list[str], i: int, j: int, rng: random.Random, language: str
) -> None:
    pieces[i], pieces[j] = pieces[j], pieces[i]


def _swap_adjacent(
    pieces: list[str], gaps: list[str], i: int, j: int, rng: random.Random, language: str
) -> None:
    if i + 1 < len(pieces):
        pieces[i], pieces[i + 1] = pieces[i + 1], pieces[i]


def _delete(
    pieces: list[str], gaps: list[str], i: int, j: int, rng: random.Random, language: str
) -> None:
    del pieces[i], gaps[i]


def _dup(
    pieces: list[str], gaps: list[str], i: int, j: int, rng: random.Random, language: str
) -> None:
    pieces.insert(i, pieces[i])
    gaps.insert(i, " ")


def _replace(
    pieces: list[str], gaps: list[str], i: int, j: int, rng: random.Random, language: str
) -> None:
    pieces[i] = pieces[j]


def _pool(
    pieces: list[str], gaps: list[str], i: int, j: int, rng: random.Random, language: str
) -> None:
    pieces[i] = rng.choice(POOL[language])


def _insert(
    pieces: list[str], gaps: list[str], i: int, j: int, rng: random.Random, language: str
) -> None:
    pieces.insert(i, rng.choice(POOL[language]))
    gaps.insert(i, " ")


def _number(
    pieces: list[str], gaps: list[str], i: int, j: int, rng: random.Random, language: str
) -> None:
    pieces[i] = re.sub(r"\d+", lambda m: str(int(m.group()) + 1), pieces[i], count=1)


def _unquote(
    pieces: list[str], gaps: list[str], i: int, j: int, rng: random.Random, language: str
) -> None:
    if pieces[i].startswith('"') and language == "sql":
        pieces[i] = pieces[i][1:-1]


def _case(
    pieces: list[str], gaps: list[str], i: int, j: int, rng: random.Random, language: str
) -> None:
    if pieces[i].upper() in KEYWORDS:
        pieces[i] = pieces[i].lower()


def _comment(
    pieces: list[str], gaps: list[str], i: int, j: int, rng: random.Random, language: str
) -> None:
    gaps[i] = " -- c\n" if language == "sql" else "  # c\n"


def _newline(
    pieces: list[str], gaps: list[str], i: int, j: int, rng: random.Random, language: str
) -> None:
    if language == "sql":
        gaps[i] = "\n   "


SOURCE_FORMS: Final = (
    'AS t("x")', 'AS t("a", "b")', "TABLESAMPLE (10 PERCENT)", "TABLESAMPLE RESERVOIR (5 ROWS)",
    'PIVOT(SUM("a") FOR "b" IN (1))', 'UNPIVOT(v FOR n IN ("a"))', "AT (VERSION => 1)",
)  # fmt: skip


def _after_source(
    pieces: list[str], gaps: list[str], i: int, j: int, rng: random.Random, language: str
) -> None:
    """Put something that changes what the table is right after an input's name."""
    places = [k for k, piece in enumerate(pieces) if piece.startswith("{")]
    if language == "sql" and places:
        k = rng.choice(places)
        pieces[k] = pieces[k] + " " + rng.choice(SOURCE_FORMS)


OPERATORS: Final = (
    _delete, _dup, _swap, _swap_adjacent, _replace, _pool, _insert, _number, _unquote, _case,
    _comment, _newline, _after_source, _after_source,
)  # fmt: skip


def _mutate(code: str, language: str, rng: random.Random) -> str:
    spans = [m.span() for m in LEX.finditer(code)]
    pieces = [code[a:b] for a, b in spans]
    gaps = [code[spans[i][1] : spans[i + 1][0]] for i in range(len(spans) - 1)] + [""]
    head = code[: spans[0][0]]
    i, j = rng.randrange(len(pieces)), rng.randrange(len(pieces))
    rng.choice(OPERATORS)(pieces, gaps, i, j, rng, language)
    return head + "".join(p + g for p, g in zip(pieces, gaps, strict=False))


def mutants(
    step: StepType,
    sets: Sequence[Mapping[str, Any]],
    context: Context,
    *,
    seed: str,
    per_set: int = 3,
    language: str = "sql",
) -> list[Mutant]:
    """Code generated from each parameter set, changed at the level of tokens (a token deleted,
    duplicated, swapped, replaced, a keyword in lower case, a name unquoted, a comment, a new
    line), `per_set` times each, with fixed seeds. A change that leaves the code as it was is
    left out."""
    rng = random.Random(f"WP-M2-24/mutants/{seed}")
    found: list[Mutant] = []
    for params in sets:
        code = generate(step, params, context, language=language)
        for _ in range(per_set):
            mutated = code
            for _ in range(rng.choice([1, 1, 2])):
                mutated = _mutate(mutated, language, rng)
            if mutated != code:
                found.append(Mutant(mutated, copy.deepcopy(dict(params))))
    return found


@dataclass(frozen=True, slots=True)
class MutationReport:
    mutants: int
    accepted: int
    different: list[Mutant]
    not_running: list[Mutant]


def mutation(
    step: StepType,
    found: Sequence[Mutant],
    context: Context,
    tables: Tables,
    *,
    matcher: Callable[..., dict[str, Any]] = match,
) -> MutationReport:
    """Run every accepted mutant, and the code generated from the parameters it was accepted
    with, on DuckDB. `different` holds those that give other rows or columns, `not_running` those
    that the engine refuses although the code generated from the same parameters runs; both must
    be empty. A mutant and its regeneration that fail alike (a column the tables lack) are not a
    difference: the parameters say what the code says."""
    accepted = 0
    different: list[Mutant] = []
    not_running: list[Mutant] = []
    for mutant in found:
        try:
            params = matcher(step, mutant.code, context)
        except NoMatch:
            continue
        accepted += 1
        try:
            generated = tables.sql(generate(step, params, context), context)
        except ValidationFailedError:
            different.append(mutant)  # accepted with parameters that are not a valid step
            continue
        edited = tables.sql(mutant.code, context)
        if edited[0] == "error" and generated[0] == "error":
            continue  # both name a column the tables do not have: the form says what the code says
        if edited[0] == "error":
            not_running.append(mutant)
        elif edited != generated:
            different.append(mutant)
    return MutationReport(len(found), accepted, different, not_running)
