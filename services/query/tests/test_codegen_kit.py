# SPDX-License-Identifier: AGPL-3.0-or-later
"""The shared test kit of the step types (WP-M2-24, acceptance criteria 2, 5 and the Python part
of the contract): the round-trip property, determinism, equivalence with the plan node and the
mutation test, run over every fixture type, and shown to fail when something is wrong.

A step type's own tests call the same functions with their own types and parameter sets."""

import copy
from pathlib import Path
from typing import Any

import pytest
from datalab_query.codegen import Context, NoMatch, generate, kit, match, sqlkit
from datalab_query.codegen.kit.params import runnable_sets
from datalab_query.codegen.kit.sql_types import FILTER, GROUP, PIVOT, SELECT
from datalab_query.planner.steptypes import StepType

SQL = [t for t in kit.FIXTURE_TYPES if t.language == "sql"]
PYTHON = [t for t in kit.FIXTURE_TYPES if t.language == "python"]
EVERY_TYPE = pytest.mark.parametrize("step", kit.FIXTURE_TYPES, ids=lambda t: t.type)


def language_of(step: StepType) -> str:
    return step.language


@pytest.fixture(scope="module")
def tables(tmp_path_factory: pytest.TempPathFactory) -> kit.Tables:
    return kit.Tables(tmp_path_factory.mktemp("kit"))


@pytest.mark.req("FR-CODE-005")
@EVERY_TYPE
def test_the_parameter_sets_are_valid_varied_and_the_same_every_time(step: StepType) -> None:
    sets = kit.parameter_sets(step.type)
    assert len(sets) == 100
    assert sets == kit.parameter_sets(step.type)
    assert len({repr(s) for s in sets}) > 90
    context = kit.CONTEXTS[step.type]
    for params in sets:  # valid: generated without a refusal
        generate(step, params, context, language=language_of(step))


@pytest.mark.req("FR-CODE-005")
@EVERY_TYPE
def test_match_of_generate_gives_back_the_parameters(step: StepType) -> None:
    """Acceptance criterion 2, for every type registered here: 100 seeded random parameter sets
    with awkward names (quotes, accents, braces, comment markers)."""
    kit.round_trip(
        step, kit.parameter_sets(step.type), kit.CONTEXTS[step.type], language=language_of(step)
    )


@pytest.mark.req("FR-CODE-002")
@EVERY_TYPE
def test_generation_is_deterministic(step: StepType) -> None:
    kit.determinism(
        step, kit.parameter_sets(step.type, 30), kit.CONTEXTS[step.type], language=language_of(step)
    )


@pytest.mark.req("FR-CODE-003")
@EVERY_TYPE
def test_names_are_kept_as_typed_and_no_internal_identifier_leaks(step: StepType) -> None:
    for params in kit.parameter_sets(step.type, 30):
        code = generate(step, params, kit.CONTEXTS[step.type], language=language_of(step))
        assert "__in_" not in code
        assert "\t" not in code and "\r" not in code


@pytest.mark.req("FR-CODE-005")
def test_the_round_trip_fails_for_a_type_that_does_not_round_trip() -> None:
    lossy = FILTER.__class__(
        **{**FILTER.__dict__, "matchers": {"recipe": lambda code, context: {
            "condition": {"field": "x", "op": "eq", "value": 1}}}}
    )  # fmt: skip
    with pytest.raises(AssertionError):
        kit.round_trip(lossy, kit.parameter_sets(FILTER.type, 5), kit.CONTEXTS[FILTER.type])


@pytest.mark.req("FR-CODE-002")
def test_determinism_fails_for_a_generator_that_varies() -> None:
    counter = iter(range(10_000))
    varying = FILTER.__class__(
        **{**FILTER.__dict__, "generators": {"recipe": lambda p, c: "-- " + str(next(counter))}}
    )
    with pytest.raises(AssertionError):
        kit.determinism(varying, kit.parameter_sets(FILTER.type, 3), kit.CONTEXTS[FILTER.type])


@pytest.mark.req("FR-CODE-001")
@pytest.mark.parametrize("step", [FILTER, SELECT], ids=lambda t: t.type)
def test_the_generated_sql_and_the_plan_node_give_the_same_rows(
    step: StepType, tables: kit.Tables
) -> None:
    kit.equivalence(step, runnable_sets(step.type), kit.CONTEXTS[step.type], tables)


@pytest.mark.req("FR-CODE-001")
def test_equivalence_fails_when_the_plan_node_does_something_else(tables: kit.Tables) -> None:
    wrong = SELECT.__class__(
        **{**SELECT.__dict__, "plan": lambda params, inputs, context: inputs[0]}
    )
    with pytest.raises(AssertionError):
        kit.equivalence(wrong, runnable_sets(SELECT.type, 10), kit.CONTEXTS[SELECT.type], tables)


@pytest.mark.req("FR-CODE-006")
@pytest.mark.parametrize("step", SQL, ids=lambda t: t.type)
def test_no_accepted_mutant_changes_the_result(step: StepType, tables: kit.Tables) -> None:
    """Mutants of generated code are run on DuckDB: the ones the engine accepts return the rows of
    the parameters they were accepted with, and run when those do."""
    context = kit.CONTEXTS[step.type]
    found = kit.mutants(step, runnable_sets(step.type), context, seed=step.type)
    assert len(found) >= 200
    report = kit.mutation(step, found, context, tables)
    assert report.accepted > 20, "the mutants must include code that is still accepted"
    assert report.different == [] and report.not_running == []


@pytest.mark.req("FR-CODE-006")
def test_the_mutation_test_catches_a_matcher_that_accepts_too_much(tables: kit.Tables) -> None:
    """A tree matcher that reads the list of columns and looks at nothing else accepts mutants
    that change the result, and the kit sees them. (The engine's matching does not.)"""
    context = kit.CONTEXTS[SELECT.type]

    def lenient(step: StepType, code: str, ctx: Context, **_: Any) -> dict[str, Any]:
        found = sqlkit.parse_select(code, ctx)
        return {"columns": [sqlkit.column(item, ()) for item in found.expressions]}

    found = kit.mutants(SELECT, runnable_sets(SELECT.type), context, seed="lenient", per_set=10)
    report = kit.mutation(SELECT, found, context, tables, matcher=lenient)
    assert report.different or report.not_running


@pytest.mark.req("FR-CODE-006")
def test_mutants_are_the_same_every_time_and_differ_from_the_code(tables: kit.Tables) -> None:
    sets = runnable_sets(GROUP.type, 20)
    context = kit.CONTEXTS[GROUP.type]
    first = kit.mutants(GROUP, sets, context, seed="x")
    assert first == kit.mutants(GROUP, copy.deepcopy(sets), context, seed="x")
    assert first != kit.mutants(GROUP, sets, context, seed="y")
    assert all(m.code != generate(GROUP, m.params, context) for m in first)


# --- The Python target: the contract part -----------------------------------------------------


@pytest.mark.req("FR-CODE-001")
@pytest.mark.req("FR-CODE-004")
def test_python_code_is_generated_for_the_pandas_example_of_the_specification() -> None:
    impute = PYTHON[0]
    params = {
        "columns": [
            {"column": "Age", "strategy": "mean"},
            {"column": "City", "strategy": "constant", "value": "?"},
        ]
    }
    code = generate(impute, params, kit.CONTEXTS[impute.type], language="python")
    assert code == (
        "df_imputed = df.copy()\n"
        'df_imputed["Age"] = df_imputed["Age"].fillna(df_imputed["Age"].mean())\n'
        'df_imputed["City"] = df_imputed["City"].fillna("?")'
    )
    assert match(impute, code, kit.CONTEXTS[impute.type], language="python") == params


@pytest.mark.req("FR-CODE-005")
def test_python_differences_are_kept_or_refused_as_for_sql() -> None:
    impute = PYTHON[0]
    context = kit.CONTEXTS[impute.type]
    base = (
        "df_imputed = df.copy()\n"
        'df_imputed["Age"] = df_imputed["Age"].fillna(df_imputed["Age"].mean())'
    )
    params = {"columns": [{"column": "Age", "strategy": "mean"}]}
    for kept in (
        base.replace('"', "'"),
        base + "  # the mean\n",
        base.replace("df_imputed[", "df_imputed [").replace("(", "( ", 1),
    ):
        assert match(impute, kept, context, language="python") == params
    for refused in (
        base.replace(".mean()", ".mean(skipna=True)"),
        base.replace("Age", "Age").replace('"Age"].fillna', '"Other"].fillna', 1),
        base + "\nprint(df_imputed)",
        "df_imputed = df.copy(\n",
        "import os\n" + base,
    ):
        with pytest.raises(NoMatch):
            match(impute, refused, context, language="python")


@pytest.mark.req("FR-CODE-006")
def test_python_code_is_parsed_and_never_run() -> None:
    impute = PYTHON[0]
    code = '__import__("os").system("touch /tmp/should-not-exist")\n'
    with pytest.raises(NoMatch):
        match(impute, code, kit.CONTEXTS[impute.type], language="python")
    assert not Path("/tmp/should-not-exist").exists()  # noqa: S108 - the point of the test


@pytest.mark.req("FR-CODE-005")
def test_pivot_values_with_the_same_text_are_refused_as_parameters() -> None:
    from datalab_common.errors import ValidationFailedError

    params = {"index": ["a"], "column": "b", "values": [1, "1"], "value_column": "c", "agg": "sum"}
    with pytest.raises(ValidationFailedError) as raised:
        generate(PIVOT, params, kit.CONTEXTS[PIVOT.type])
    assert raised.value.problems[0].code == "not_distinct"
