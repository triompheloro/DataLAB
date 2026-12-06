# SPDX-License-Identifier: AGPL-3.0-or-later
# ruff: noqa: E501
# Justification: E501 - a case is a piece of code kept whole, so that it reads as the edit it is
"""Generation and matching of SQL (steps.md, "Generation and matching"; ADR-0009; WP-M2-24,
acceptance criteria 1, 3, 4 and 6): the core area, tested over the fixture step types of the kit.

Each difference steps.md names as kept or refused is its own case, and the refusals are tested as
carefully as the successes."""

import copy
from typing import Any

import pytest
from datalab_common.errors import ValidationFailedError
from datalab_query.codegen import (
    Context,
    NoMatch,
    UnsupportedLanguageError,
    apply_code_edit,
    closest_type,
    generate,
    match,
    reconcile_code,
)
from datalab_query.codegen.kit import CONTEXTS, fixture_registry
from datalab_query.codegen.kit.sql_types import FILTER, GROUP, JOIN, PIVOT, SELECT
from datalab_query.planner.steptypes import StepRegistry

INPUT = Context.of("input", output="paid_orders")
PAID = {"condition": {"field": "Status", "op": "eq", "value": "paid"}}
PAID_AND = {
    "condition": {
        "all": [
            {"field": "Status", "op": "eq", "value": "paid"},
            {"any": [{"field": "Amount", "op": "ge", "value": 100}, {"field": "Region", "op": "in", "value": ["N", "S"]}]},
        ]
    }
}  # fmt: skip
GROUP_PARAMS = {
    "by": ["Region"],
    "aggs": [
        {"column": "Amount", "func": "sum", "as": "Total"},
        {"column": None, "func": "count", "as": "Orders"},
    ],
}
GROUP_CODE = (
    'SELECT "Region", SUM("Amount") AS "Total", COUNT(*) AS "Orders"\n'
    'FROM {input}\nGROUP BY "Region"'
)


# --- Criterion 1: deterministic and readable --------------------------------------------------


@pytest.mark.req("FR-CODE-001")
@pytest.mark.req("FR-CODE-003")
def test_the_example_of_the_specification_is_generated_exactly() -> None:
    code = generate(FILTER, PAID, INPUT)
    assert code == "SELECT *\nFROM {input}\nWHERE \"Status\" = 'paid'"


@pytest.mark.req("FR-CODE-002")
def test_the_same_parameters_and_context_give_the_same_bytes() -> None:
    first = generate(FILTER, PAID_AND, INPUT)
    again = generate(FILTER, copy.deepcopy(PAID_AND), Context.of("input", output="paid_orders"))
    assert first.encode() == again.encode()
    assert first == (
        "SELECT *\nFROM {input}\n"
        "WHERE \"Status\" = 'paid' AND (\"Amount\" >= 100 OR \"Region\" IN ('N', 'S'))"
    )


@pytest.mark.req("FR-CODE-003")
def test_the_code_is_readable_one_clause_per_line_names_as_typed_no_internal_name() -> None:
    code = generate(GROUP, GROUP_PARAMS, INPUT)
    assert code == GROUP_CODE
    awkward = {"columns": ["Total (EUR)", 'a"b', "Café", "{input}", "select"]}
    text = generate(SELECT, awkward, INPUT)
    assert text == 'SELECT "Total (EUR)", "a""b", "Café", "{input}", "select"\nFROM {input}'
    assert "__in_" not in text and "\r" not in text


@pytest.mark.req("FR-CODE-003")
def test_a_long_list_is_one_item_per_line() -> None:
    names = [f"Column number {n}" for n in range(8)]
    code = generate(SELECT, {"columns": names}, INPUT)
    lines = code.split("\n")
    assert lines[0] == "SELECT"
    assert lines[1] == '  "Column number 0",'
    assert lines[-1] == "FROM {input}"
    assert match(SELECT, code, INPUT) == {"columns": names}


@pytest.mark.req("FR-CODE-003")
def test_several_inputs_are_written_by_name_and_a_single_one_as_input() -> None:
    params = {"kind": "left", "keys": [{"left": "Id", "right": "CustomerId"}], "bring": ["Name"]}
    code = generate(JOIN, params, CONTEXTS["fixture.join"])
    assert code == (
        'SELECT l.*, r."Name"\nFROM {orders} AS l\n'
        'LEFT JOIN {customers} AS r\n  ON l."Id" = r."CustomerId"'
    )


@pytest.mark.req("FR-CODE-002")
def test_parameters_that_break_the_type_are_not_generated_the_field_is_named() -> None:
    with pytest.raises(ValidationFailedError) as raised:
        generate(GROUP, {"by": ["a", "a"], "aggs": GROUP_PARAMS["aggs"]}, INPUT)
    assert [(p.path, p.code) for p in raised.value.problems] == [("/params/by", "not_distinct")]
    with pytest.raises(ValidationFailedError) as raised:
        generate(FILTER, {"condition": {"field": "a", "op": "bad", "value": 1}}, INPUT)
    assert raised.value.problems[0].path.startswith("/params/condition")


@pytest.mark.req("FR-CODE-001")
def test_a_type_without_a_generator_for_the_language_is_refused() -> None:
    with pytest.raises(UnsupportedLanguageError):
        generate(FILTER, PAID, INPUT, language="python")
    with pytest.raises(UnsupportedLanguageError):
        match(FILTER, "x = 1", INPUT, language="python")


# --- Criterion 3: the kept differences --------------------------------------------------------

BASE = "SELECT *\nFROM {input}\nWHERE \"Status\" = 'paid' AND (\"Amount\" >= 100 OR \"Region\" IN ('N', 'S'))"
KEPT = {
    "formatting": "SELECT *\n\n\n  FROM   {input}\n\n  WHERE \"Status\" = 'paid' AND (\"Amount\" >= 100 OR \"Region\" IN ('N', 'S'))",
    "one line": "SELECT * FROM {input} WHERE \"Status\" = 'paid' AND (\"Amount\" >= 100 OR \"Region\" IN ('N', 'S'))",
    "final semicolon": BASE + ";",
    "line comment": BASE.replace("WHERE", "-- keep the paid ones\nWHERE"),
    "block comment": BASE.replace("AND", "/* both */ AND"),
    "keyword case": BASE.replace("SELECT", "select").replace("FROM", "from").replace("WHERE", "where").replace("AND", "and").replace("OR", "or"),
    "redundant parentheses": BASE.replace("\"Status\" = 'paid'", "(\"Status\" = 'paid')"),
    "parentheses around all": BASE.replace("WHERE ", "WHERE (") + ")",
    "inner parentheses on a comparison": BASE.replace('"Amount" >= 100', '("Amount" >= 100)'),
}  # fmt: skip


@pytest.mark.req("FR-CODE-005")
@pytest.mark.parametrize("name", list(KEPT))
def test_a_kept_difference_matches_and_returns_the_same_parameters(name: str) -> None:
    assert match(FILTER, KEPT[name], INPUT) == PAID_AND


@pytest.mark.req("FR-CODE-005")
def test_commutative_operands_are_kept_and_the_parameters_follow_the_order_written() -> None:
    swapped = (
        "SELECT *\nFROM {input}\n"
        "WHERE (\"Region\" IN ('N', 'S') OR \"Amount\" >= 100) AND \"Status\" = 'paid'"
    )
    found = match(FILTER, swapped, INPUT)
    assert found["condition"]["all"][0] == {"any": [
        {"field": "Region", "op": "in", "value": ["N", "S"]},
        {"field": "Amount", "op": "ge", "value": 100},
    ]}  # fmt: skip
    assert match(FILTER, generate(FILTER, found, INPUT), INPUT) == found


@pytest.mark.req("FR-CODE-005")
def test_the_group_by_in_another_order_is_kept() -> None:
    params = {**GROUP_PARAMS, "by": ["Region", "Year"]}
    code = generate(GROUP, params, INPUT).replace(
        'GROUP BY "Region", "Year"', 'GROUP BY "Year", "Region"'
    )
    assert match(GROUP, code, INPUT) == params


@pytest.mark.req("FR-CODE-005")
def test_aliases_of_tables_are_kept() -> None:
    params = {"kind": "inner", "keys": [{"left": "Id", "right": "CustomerId"}], "bring": ["Name"]}
    code = 'SELECT o.*, c."Name"\nFROM {orders} AS o\nJOIN {customers} AS c\n  ON c."CustomerId" = o."Id"'
    assert match(JOIN, code, CONTEXTS["fixture.join"]) == params


@pytest.mark.req("FR-CODE-005")
def test_a_changed_constant_or_column_changes_the_parameters_and_the_form_follows() -> None:
    changed = BASE.replace("100", "250").replace('"Region"', '"Zone"').replace("'paid'", "'open'")
    found = match(FILTER, changed, INPUT)
    assert found["condition"]["all"][0] == {"field": "Status", "op": "eq", "value": "open"}
    assert found["condition"]["all"][1]["any"] == [
        {"field": "Amount", "op": "ge", "value": 250},
        {"field": "Zone", "op": "in", "value": ["N", "S"]},
    ]


@pytest.mark.req("FR-CODE-005")
def test_an_integer_stays_an_integer_and_a_decimal_a_decimal() -> None:
    for value in (3, 3.0, -2, -0.5, 1e-05):
        params = {"condition": {"field": "a", "op": "eq", "value": value}}
        found = match(FILTER, generate(FILTER, params, INPUT), INPUT)
        assert repr(found["condition"]["value"]) == repr(value)


# --- Criterion 3: the refused differences, each with a reason ---------------------------------

REFUSED = {
    "BETWEEN for two comparisons": (
        FILTER, 'SELECT *\nFROM {input}\nWHERE "Amount" BETWEEN 1 AND 5', "not_a_comparison"),
    "NOT (...)": (
        FILTER, 'SELECT *\nFROM {input}\nWHERE NOT ("Amount" > 5)', "not_a_comparison"),
    "NOT IN": (
        FILTER, "SELECT *\nFROM {input}\nWHERE \"Region\" NOT IN ('N')", "not_a_comparison"),
    "unquoted column": (
        FILTER, "SELECT *\nFROM {input}\nWHERE Status = 'paid'", "unquoted_name"),
    "USING for ON": (
        JOIN, 'SELECT l.*, r."Name"\nFROM {orders} AS l\nJOIN {customers} AS r USING ("Id")', "join_form"),
    "FILTER on an aggregate": (
        GROUP, 'SELECT "Region", SUM("Amount") FILTER (WHERE "Year" = 1) AS "Total"\nFROM {input}\nGROUP BY "Region"', "not_an_aggregate"),
    "COUNT(1) for COUNT(*)": (
        GROUP, 'SELECT "Region", COUNT(1) AS "Orders"\nFROM {input}\nGROUP BY "Region"', "not_a_column"),
    "GROUP BY ordinal": (
        GROUP, 'SELECT "Region", COUNT(*) AS "Orders"\nFROM {input}\nGROUP BY 1', "not_a_column"),
    "an unquoted group column": (
        GROUP, 'SELECT Region, COUNT(*) AS "Orders"\nFROM {input}\nGROUP BY Region', "unquoted_name"),
    "an extra clause": (
        FILTER, 'SELECT *\nFROM {input}\nWHERE "a" = 1\nORDER BY "a"', "unexpected_clause"),
    "a limit": (
        FILTER, 'SELECT *\nFROM {input}\nWHERE "a" = 1\nLIMIT 5', "unexpected_clause"),
    "another input": (
        FILTER, 'SELECT *\nFROM {other}\nWHERE "a" = 1', "engine_rejected_unknown_input"),
    "an expression for a constant": (
        FILTER, 'SELECT *\nFROM {input}\nWHERE "a" = 1 + 2', "not_a_constant"),
    "a function": (
        FILTER, 'SELECT *\nFROM {input}\nWHERE upper("a") = \'X\'', "not_a_column"),
    "a second statement": (
        FILTER, 'SELECT *\nFROM {input}\nWHERE "a" = 1; SELECT 2', "engine_rejected_multiple_statements"),
    "a column list instead of *": (
        FILTER, 'SELECT "a"\nFROM {input}\nWHERE "a" = 1', "not_select_star"),
    "an internal name written out": (
        FILTER, 'SELECT *\nFROM __in_input__\nWHERE "a" = 1', "reserved_name"),
    "a look-alike quote": (
        FILTER, "SELECT *\nFROM {input}\nWHERE “a” = 1", "engine_rejected_forbidden_characters"),
    "a unary plus": (
        FILTER, 'SELECT *\nFROM {input}\nWHERE "a" = +1', "unary_plus"),
    "an INSERT": (
        FILTER, 'INSERT INTO t VALUES (1)', "engine_rejected_not_a_select"),
}  # fmt: skip


@pytest.mark.req("FR-CODE-006")
@pytest.mark.parametrize("name", list(REFUSED))
def test_a_refused_difference_gives_no_match_and_a_reason(name: str) -> None:
    step, code, reason = REFUSED[name]
    with pytest.raises(NoMatch) as raised:
        match(step, code, CONTEXTS[step.type] if step is JOIN else INPUT)
    assert raised.value.reason == reason


@pytest.mark.req("FR-CODE-006")
def test_a_clause_the_type_does_not_name_is_refused_for_every_type() -> None:
    code = generate(
        PIVOT,
        {"index": ["a"], "column": "b", "values": [1, 2], "value_column": "c", "agg": "sum"},
        INPUT,
    )
    assert match(PIVOT, code, INPUT)["values"] == [1, 2]
    for extra in ("\nHAVING COUNT(*) > 1", "\nORDER BY 1", "\nLIMIT 3"):
        with pytest.raises(NoMatch):
            match(PIVOT, code + extra, INPUT)


@pytest.mark.req("FR-CODE-006")
def test_a_matcher_that_cannot_read_the_code_refuses_it_rather_than_failing() -> None:

    def unreadable(code: str, context: Context) -> dict[str, Any]:
        raise KeyError("missing")

    crashing = FILTER.__class__(**{**FILTER.__dict__, "matchers": {"recipe": unreadable}})
    with pytest.raises(NoMatch) as raised:
        match(crashing, 'SELECT * FROM {input} WHERE "a" = 1', INPUT)
    assert raised.value.reason == "unreadable"


@pytest.mark.req("FR-CODE-006")
def test_parameters_a_matcher_reads_that_are_not_valid_are_refused() -> None:
    liar = FILTER.__class__(
        **{
            **FILTER.__dict__,
            "matchers": {"recipe": lambda code, context: {"condition": {"all": []}}},
        }
    )
    with pytest.raises(NoMatch) as raised:
        match(liar, 'SELECT * FROM {input} WHERE "a" = 1', INPUT)
    assert raised.value.reason == "invalid_parameters"


@pytest.mark.req("FR-CODE-006")
def test_parameters_that_regenerate_other_code_are_refused() -> None:
    """The tree matcher reads valid parameters, but not what the code says: the comparison of
    canonical forms catches it."""
    forgetful = FILTER.__class__(
        **{
            **FILTER.__dict__,
            "matchers": {
                "recipe": lambda code, context: {
                    "condition": {"field": "a", "op": "eq", "value": 1}
                }
            },
        }
    )
    with pytest.raises(NoMatch) as raised:
        match(forgetful, 'SELECT *\nFROM {input}\nWHERE "a" = 1 AND "b" = 2', INPUT)
    assert raised.value.reason == "differs_from_generated"


# --- Criterion 4: the engine's parser ---------------------------------------------------------


@pytest.mark.req("FR-CODE-006")
def test_code_the_tree_matcher_accepts_and_the_engine_parser_rejects_is_refused() -> None:
    """SQLGlot drops the stray comma: the tree matcher alone reads `IN (2, 6)`."""
    from datalab_query.codegen.kit.sql_types import filter_match

    code = 'SELECT *\nFROM {input}\nWHERE "A" IN (2, , 6)'
    assert filter_match(code, INPUT) == {"condition": {"field": "A", "op": "in", "value": [2, 6]}}
    with pytest.raises(NoMatch) as raised:
        match(FILTER, code, INPUT)
    assert raised.value.reason == "engine_rejected_syntax"


@pytest.mark.req("FR-CODE-006")
def test_the_gate_looks_at_the_code_before_any_matcher_runs() -> None:
    called: list[str] = []

    def matcher(code: str, context: Context) -> dict[str, Any]:
        called.append(code)
        return PAID

    spy = FILTER.__class__(**{**FILTER.__dict__, "matchers": {"recipe": matcher}})
    with pytest.raises(NoMatch):
        match(spy, 'SELECT * FROM {input} WHERE "a" = ,', INPUT)
    assert called == []


# --- The closest type -------------------------------------------------------------------------


@pytest.mark.req("FR-CODE-006")
def test_a_refusal_names_another_type_the_code_is_an_instance_of_when_there_is_one() -> None:
    registry = fixture_registry()
    code = generate(SELECT, {"columns": ["a", "b"]}, INPUT)
    assert (
        closest_type(registry, code, INPUT, language="sql", excluding="fixture.filter")
        == "fixture.select"
    )
    assert closest_type(registry, code, INPUT, language="sql", excluding="fixture.select") is None
    other = 'SELECT "a" FROM {input} ORDER BY "a"'
    assert closest_type(registry, other, INPUT, language="sql", excluding="fixture.filter") is None


# --- Criterion 6: the conversion flow ---------------------------------------------------------


def step_of(registry: StepRegistry, **changes: Any) -> dict[str, Any]:
    found: dict[str, Any] = {
        "id": "s_8f2k1q",
        "type": "fixture.filter",
        "type_version": 1,
        "name": "Keep paid orders",
        "enabled": True,
        "output": "paid_orders",
        "params": copy.deepcopy(PAID),
        "code": None,
        "note": "mine",
    }
    return {**found, **changes}


@pytest.fixture
def registry() -> StepRegistry:
    from pathlib import Path

    from datalab_query.planner.steptypes import load

    found = load(Path(__file__).resolve().parents[3] / "steps")
    found.types.update(fixture_registry().types)
    return found


@pytest.mark.req("FR-CODE-005")
def test_edited_code_that_still_matches_updates_the_form_and_keeps_the_text(
    registry: StepRegistry,
) -> None:
    text = "select * from {input}\n-- paid\nwhere \"Status\" = 'open'"
    edit = apply_code_edit(registry, step_of(registry), text, INPUT)
    assert edit.matched and not edit.converted and not edit.needs_confirmation
    assert edit.step["params"] == {"condition": {"field": "Status", "op": "eq", "value": "open"}}
    assert edit.step["code"] == text
    assert edit.step["type"] == "fixture.filter" and edit.step["note"] == "mine"


@pytest.mark.req("FR-CODE-005")
def test_code_equal_to_the_generated_one_leaves_the_step_graphical(registry: StepRegistry) -> None:
    edit = apply_code_edit(registry, step_of(registry), generate(FILTER, PAID, INPUT), INPUT)
    assert edit.matched and edit.step["code"] is None


@pytest.mark.req("FR-CODE-006")
def test_code_that_does_not_match_changes_nothing_until_the_client_confirms(
    registry: StepRegistry,
) -> None:
    before = step_of(registry)
    code = 'SELECT *\nFROM {input}\nWHERE "Status" = \'paid\'\nORDER BY "Status"'
    edit = apply_code_edit(registry, before, code, INPUT)
    assert edit.needs_confirmation and not edit.converted and not edit.matched
    assert edit.reason == "unexpected_clause"
    assert edit.step == before


@pytest.mark.req("FR-CODE-006")
def test_confirmed_conversion_makes_a_code_step_that_keeps_the_text_and_the_rest(
    registry: StepRegistry,
) -> None:
    code = 'SELECT *\nFROM {input}\nWHERE "Status" = \'paid\'\nORDER BY "Status" -- sorted\n'
    edit = apply_code_edit(registry, step_of(registry), code, INPUT, confirm=True)
    assert edit.converted and not edit.needs_confirmation
    step = edit.step
    assert (step["type"], step["type_version"], step["params"]) == ("code.sql", 1, {})
    assert step["code"] == code
    assert (step["id"], step["name"], step["output"], step["note"], step["enabled"]) == (
        "s_8f2k1q", "Keep paid orders", "paid_orders", "mine", True,
    )  # fmt: skip


@pytest.mark.req("FR-CODE-006")
def test_confirming_a_code_that_matches_does_not_convert_it(registry: StepRegistry) -> None:
    edit = apply_code_edit(
        registry, step_of(registry), generate(FILTER, PAID, INPUT), INPUT, confirm=True
    )
    assert edit.matched and not edit.converted and edit.step["type"] == "fixture.filter"


@pytest.mark.req("FR-CODE-006")
def test_the_edit_of_a_code_step_is_the_text_and_never_a_conversion(registry: StepRegistry) -> None:
    code_step = {
        "id": "s_aaaaaa",
        "type": "code.sql",
        "type_version": 1,
        "params": {},
        "code": "SELECT 1",
    }
    edit = apply_code_edit(registry, code_step, "SELECT 2", INPUT)
    assert edit.step["code"] == "SELECT 2" and not edit.converted and not edit.needs_confirmation


@pytest.mark.req("FR-CODE-005")
def test_an_invalid_step_is_refused_naming_the_field(registry: StepRegistry) -> None:
    with pytest.raises(ValidationFailedError) as raised:
        apply_code_edit(registry, step_of(registry, params={"condition": {}}), "SELECT 1", INPUT)
    assert raised.value.problems


@pytest.mark.req("FR-CODE-005")
def test_the_kept_code_is_dropped_when_the_form_no_longer_agrees_with_it(
    registry: StepRegistry,
) -> None:
    text = "select * from {input} where \"Status\" = 'paid'"
    agreeing = step_of(registry, code=text)
    assert reconcile_code(registry, agreeing, INPUT)["code"] == text
    changed = step_of(
        registry, code=text, params={"condition": {"field": "Status", "op": "eq", "value": "open"}}
    )
    assert reconcile_code(registry, changed, INPUT)["code"] is None
    stale = step_of(registry, code="SELECT 1")
    assert reconcile_code(registry, stale, INPUT)["code"] is None
    assert reconcile_code(registry, step_of(registry), INPUT)["code"] is None


# --- What is attached to the input table (review F1) ------------------------------------------

SOURCE_FORMS = {
    "a column list of one": ' AS t("x")',
    "a column list that swaps columns": ' AS t("Amount", "Region")',
    "a sample": " TABLESAMPLE (10 PERCENT)",
    "a reservoir sample": " TABLESAMPLE RESERVOIR (5 ROWS)",
    "a pivot": ' PIVOT(SUM("a") FOR "b" IN (1))',
    "an unpivot": ' UNPIVOT(v FOR n IN ("a"))',
    "a version": " AT (VERSION => 1)",
}
SQL_FIXTURES = [FILTER, GROUP, JOIN, PIVOT, SELECT]


def _with_source_form(code: str, form: str, *, before_alias: bool) -> list[str]:
    """The code with `form` after each input (and after its alias, written `AS l` or `AS r`):
    one variant per input. A column list on an aliased table is written on the alias."""
    import re

    found = []
    for m in re.finditer(r"\{\w+\}( AS [lr])?", code):
        text = m.group(0)
        if form.startswith(" AS t(") and m.group(1):
            replacement = text + form[len(" AS t") :]
        elif form.startswith(" AS t("):
            replacement = text + form
        else:
            replacement = text + form
        found.append(code[: m.start()] + replacement + code[m.end() :])
    return found


@pytest.mark.req("FR-CODE-006")
@pytest.mark.parametrize("name", list(SOURCE_FORMS))
@pytest.mark.parametrize("step", SQL_FIXTURES, ids=lambda t: t.type)
def test_anything_attached_to_an_input_table_is_refused_for_every_type(
    step: Any, name: str
) -> None:
    from datalab_query.codegen.kit import parameter_sets

    context = CONTEXTS[step.type]
    code = generate(step, parameter_sets(step.type, 3)[0], context)
    variants = _with_source_form(code, SOURCE_FORMS[name], before_alias=False)
    assert variants
    for edited in variants:
        with pytest.raises(NoMatch):
            match(step, edited, context)


@pytest.mark.req("FR-CODE-006")
@pytest.mark.parametrize("name", list(SOURCE_FORMS))
def test_the_canonical_comparison_catches_what_a_matcher_does_not_look_at(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """A matcher that checks nothing about the table is still not fooled: the code it reads
    differs from the code its parameters generate."""
    from datalab_query.codegen import sqlkit

    def lenient(table: Any, context: Context, index: int) -> set[str]:
        alias = table.args.get("alias")
        return {str(alias.this.this)} if alias is not None else set()

    monkeypatch.setattr(sqlkit, "input_table", lenient)
    for step in (FILTER, GROUP, JOIN):
        from datalab_query.codegen.kit import parameter_sets

        context = CONTEXTS[step.type]
        code = generate(step, parameter_sets(step.type, 3)[0], context)
        for edited in _with_source_form(code, SOURCE_FORMS[name], before_alias=False):
            with pytest.raises(NoMatch):
                match(step, edited, context)


@pytest.mark.req("FR-CODE-006")
def test_a_column_with_a_database_or_a_mark_is_refused() -> None:
    for code in (
        'SELECT *\nFROM {input}\nWHERE "db"."t"."Amount" = 1',
        'SELECT *\nFROM {input}\nWHERE "t"."Amount" = 1',
    ):
        with pytest.raises(NoMatch):
            match(FILTER, code, INPUT)
    join = 'SELECT l.*, r."Name"\nFROM {orders} AS l\nJOIN {customers} AS r\n  ON x.l."Id" = r."CustomerId"'
    with pytest.raises(NoMatch):
        match(JOIN, join, CONTEXTS["fixture.join"])


# --- Cost of a refusal (review N1) and numbers that are not numbers (N2) ----------------------


@pytest.mark.req("NFR-SEC-008")
def test_a_text_full_of_comments_is_refused_at_once() -> None:
    import time

    from datalab_query.codegen import match_with_closest

    code = "".join(['SELECT *\nFROM {input}\nWHERE "a" = 1 ', "/**/" * 24_000])
    started = time.monotonic()
    with pytest.raises(NoMatch) as raised:
        match_with_closest(fixture_registry(), FILTER, code, INPUT)
    assert time.monotonic() - started < 1.0
    assert raised.value.reason == "engine_rejected_too_large"
    with pytest.raises(NoMatch):
        match(FILTER, "-- c\n" * 600 + 'SELECT * FROM {input} WHERE "a" = 1', INPUT)


@pytest.mark.req("NFR-SEC-008")
def test_the_code_is_parsed_once_whatever_the_number_of_types(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from datalab_query import codegen
    from datalab_query.codegen import engine

    calls: list[str] = []
    real = engine.check_engine_parses  # type: ignore[attr-defined]

    def counting(sql: str, inputs: Any) -> None:
        calls.append(sql)
        real(sql, inputs)

    monkeypatch.setattr(engine, "check_engine_parses", counting)
    with pytest.raises(NoMatch):
        codegen.match_with_closest(
            fixture_registry(), FILTER, 'SELECT "a", "b"\nFROM {input}', INPUT
        )
    assert len(calls) == 1


@pytest.mark.req("FR-CODE-002")
@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_a_number_that_is_not_finite_is_refused_as_a_parameter(bad: float) -> None:
    from datalab_query.codegen import pykit, sqlkit

    params = {"condition": {"field": "a", "op": "eq", "value": bad}}
    with pytest.raises(ValidationFailedError) as raised:
        generate(FILTER, params, INPUT)
    assert raised.value.problems[0].code == "invalid_value"
    assert raised.value.problems[0].path == "/params/condition/value"
    with pytest.raises(ValueError, match="finite"):
        sqlkit.literal(bad)
    with pytest.raises(ValueError, match="finite"):
        pykit.value(bad)
