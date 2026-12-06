# SPDX-License-Identifier: AGPL-3.0-or-later
"""Plan composition (WP-M2-09, acceptance criteria 3 and 6; steps.md, "Plan building"): the
steps of a recipe become one plan, chained by their inputs, from parameters only."""

import uuid
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pyarrow as pa  # type: ignore[import-untyped]  # pyarrow ships no type stubs
import pyarrow.parquet as pq  # type: ignore[import-untyped]  # pyarrow ships no type stubs
import pytest
from datalab_common.errors import PermissionDeniedError, ValidationFailedError
from datalab_common.layout import extract_part
from datalab_query.guard import Relation
from datalab_query.guard.connection import locked_connection
from datalab_query.planner.plan import (
    ExtractSource,
    Materialise,
    PlanNode,
    Scan,
    Union,
    parse_plan,
)
from datalab_query.planner.recipe import MAX_STEPS, compose
from datalab_query.sqlgen.relation import build

from .helpers import make_extract
from .steptypes_kit import fixture_type, registry_with_fixtures

COLUMNS = ("id", "grp", "value", "label")


def union_plan(params: dict[str, Any], inputs: Any, context: Any) -> PlanNode:
    return Union(inputs=tuple(inputs), distinct=False)


DOUBLE = fixture_type(
    "fixture.double", {"type": "object", "additionalProperties": False}, union_plan
)
REGISTRY = registry_with_fixtures(DOUBLE)


def s(
    identifier: str, kind: str, params: dict[str, Any] | None = None, **more: Any
) -> dict[str, Any]:
    found = {
        "id": f"s_{identifier}",
        "type": kind,
        "type_version": 1,
        "enabled": True,
        "params": params if params is not None else {},
    }
    return {**found, **more}


def filter_step(identifier: str, grp: int, **more: Any) -> dict[str, Any]:
    return s(identifier, "fixture.filter", {"column": "grp", "equals": grp}, **more)


def sql_step(identifier: str, code: str, **more: Any) -> dict[str, Any]:
    return s(identifier, "code.sql", code=code, **more)


@pytest.fixture
def extract(tmp_path: Path) -> tuple[ExtractSource, Path]:
    return make_extract(tmp_path, 60)[0], tmp_path


@pytest.fixture
def inputs(extract: tuple[ExtractSource, Path]) -> dict[str, Relation]:
    return {"orders": Relation(Scan(source=extract[0]), COLUMNS)}


def run(plan: PlanNode, root: Path) -> list[tuple[Any, ...]]:
    with locked_connection(root) as engine:
        return build(engine, parse_plan(plan.model_dump_json()), root).fetchall()


# --- Acceptance criterion 3 -------------------------------------------------------------------


@pytest.mark.req("FR-PREP-047")
def test_several_steps_over_a_source_give_one_plan_equal_to_the_step_by_step_result(
    extract: tuple[ExtractSource, Path], inputs: dict[str, Relation]
) -> None:
    source, root = extract
    steps = [
        filter_step("aaaaaa", 2),
        s("bbbbbb", "fixture.project", {"columns": ["id", "label"]}),
        s("cccccc", "fixture.sort", {"column": "id", "descending": True}),
        s("dddddd", "fixture.limit", {"count": 4}),
    ]
    composed = compose(REGISTRY, steps, inputs)
    result = run(composed.plan, root)
    assert result == [(57, "row-57"), (52, "row-52"), (47, "row-47"), (42, "row-42")]
    # Step by step: every step runs alone on the stored result of the one before.
    current = source
    names: tuple[str, ...] = COLUMNS
    names_after: tuple[str, ...]
    rows: list[tuple[Any, ...]] = []
    for index, step in enumerate(steps):
        alone = compose(
            REGISTRY,
            [{**step, "inputs": ["orders"]}],
            {"orders": Relation(Scan(source=current), names)},
        )
        rows = run(alone.plan, root)
        names_after = COLUMNS if index == 0 else ("id", "label")
        current = store(rows, root, names_after)
        names = names_after
    assert rows == result
    assert set(composed.step_plans) == {step["id"] for step in steps}


def store(rows: list[tuple[Any, ...]], root: Path, names: tuple[str, ...]) -> ExtractSource:
    """Write rows as a Parquet extract of their own, to be scanned by the next step."""
    dataset = uuid.uuid4()
    key = extract_part(dataset, 1, 0)
    path = root / key
    path.parent.mkdir(parents=True)
    columns = {
        n: pa.array([row[i] for row in rows], pa.string() if n == "label" else pa.float64())
        for i, n in enumerate(names)
    }
    pq.write_table(pa.table(columns), path)
    return ExtractSource(dataset_id=dataset, version=1, files=(key,))


@pytest.mark.req("FR-PREP-047")
def test_a_disabled_step_passes_its_first_input_through(
    extract: tuple[ExtractSource, Path], inputs: dict[str, Relation]
) -> None:
    root = extract[1]
    with_sort = [
        filter_step("aaaaaa", 1),
        s("bbbbbb", "fixture.sort", {"column": "id", "descending": True}, enabled=False),
        s("cccccc", "fixture.limit", {"count": 3}),
    ]
    without = [with_sort[0], with_sort[2]]
    disabled = compose(REGISTRY, with_sort, inputs)
    absent = compose(REGISTRY, without, inputs)
    assert run(disabled.plan, root) == run(absent.plan, root)
    assert disabled.plan.model_dump_json() == absent.plan.model_dump_json()
    # Its own plan is its input's: asked for, the step shows what it received.
    assert disabled.step_plans["s_bbbbbb"] == disabled.step_plans["s_aaaaaa"]


@pytest.mark.req("FR-PREP-047")
def test_a_disabled_first_step_passes_the_source_and_a_disabled_code_step_is_not_checked(
    inputs: dict[str, Relation],
) -> None:
    composed = compose(
        REGISTRY,
        [
            s("aaaaaa", "fixture.sort", {"nothing": 1}, enabled=False),
            sql_step("bbbbbb", "drop table x", enabled=False),
        ],
        {"orders": inputs["orders"]},
    )
    assert isinstance(composed.plan, Scan)


@pytest.mark.req("FR-PREP-047")
def test_inputs_default_to_the_previous_step_and_name_steps_outputs_and_sources(
    extract: tuple[ExtractSource, Path], inputs: dict[str, Relation]
) -> None:
    root = extract[1]
    steps = [
        filter_step("aaaaaa", 3, output="threes"),
        filter_step("bbbbbb", 1, inputs=["orders"]),
        s("cccccc", "fixture.limit", {"count": 2}, inputs=["threes"]),
    ]
    composed = compose(REGISTRY, steps, inputs)
    assert [r[0] for r in run(composed.plan, root)] == [3, 8]
    assert [r[0] for r in run(composed.step_plans["s_bbbbbb"], root)][:3] == [1, 6, 11]


@pytest.mark.req("FR-PREP-047")
def test_a_step_input_that_names_nothing_or_a_later_step_is_refused_naming_the_field(
    inputs: dict[str, Relation],
) -> None:
    for bad in (["nothing"], ["s_bbbbbb"], ["s_aaaaaa"]):
        with pytest.raises(ValidationFailedError) as raised:
            compose(
                REGISTRY, [filter_step("aaaaaa", 1, inputs=bad), filter_step("bbbbbb", 1)], inputs
            )
        assert [(p.path, p.code) for p in raised.value.problems] == [
            ("/steps/0/inputs/0", "unknown_input")
        ]


@pytest.mark.req("FR-PREP-047")
def test_ids_must_be_unique_and_a_first_step_needs_a_source(inputs: dict[str, Relation]) -> None:
    with pytest.raises(ValidationFailedError) as raised:
        compose(REGISTRY, [filter_step("aaaaaa", 1), filter_step("aaaaaa", 2)], inputs)
    assert [(p.path, p.code) for p in raised.value.problems] == [("/steps/1/id", "duplicate_id")]
    two = {**inputs, "customers": inputs["orders"]}
    with pytest.raises(ValidationFailedError) as raised:
        compose(REGISTRY, [filter_step("aaaaaa", 1)], two)
    assert raised.value.problems[0].path == "/steps/0/inputs"
    with pytest.raises(ValidationFailedError):
        compose(REGISTRY, [], inputs)


@pytest.mark.req("FR-PREP-047")
def test_a_source_reference_becomes_a_scan_through_the_callers_resolver(
    extract: tuple[ExtractSource, Path],
) -> None:
    seen: list[Mapping[str, Any]] = []

    def source(reference: Mapping[str, Any]) -> Relation:
        seen.append(reference)
        return Relation(Scan(source=extract[0]), COLUMNS)

    composed = compose(
        REGISTRY,
        [filter_step("aaaaaa", 1, inputs=[{"dataset_id": "0193a1f2"}])],
        {},
        source=source,
    )
    assert seen == [{"dataset_id": "0193a1f2"}]
    assert "scan" in composed.plan.model_dump_json()


@pytest.mark.req("FR-PREP-047")
def test_the_plan_is_built_from_parameters_only_and_values_stay_values(
    extract: tuple[ExtractSource, Path], inputs: dict[str, Relation]
) -> None:
    hostile = "x' or '1'='1"
    composed = compose(
        REGISTRY,
        [s("aaaaaa", "fixture.filter", {"column": "label", "equals": hostile})],
        inputs,
    )
    assert run(composed.plan, extract[1]) == []
    assert hostile in composed.plan.model_dump_json()


@pytest.mark.req("NFR-SEC-007")
def test_the_number_of_steps_and_the_size_of_the_plan_are_bounded(
    inputs: dict[str, Relation],
) -> None:
    many = [filter_step(f"{index:06d}", 1) for index in range(MAX_STEPS + 1)]
    with pytest.raises(ValidationFailedError) as raised:
        compose(REGISTRY, many, inputs)
    assert raised.value.problems[0].code == "too_many_steps"
    # Each step reads the one before twice: the plan, written out, doubles at every step.
    doubling = [filter_step("a00000", 1)] + [
        s(
            f"d{i:05d}",
            "fixture.double",
            inputs=[f"s_{('a00000' if i == 0 else f'd{i - 1:05d}')}"] * 2,
        )
        for i in range(40)
    ]
    with pytest.raises(ValidationFailedError) as raised:
        compose(REGISTRY, doubling, inputs)
    assert raised.value.problems[0].code == "plan_too_large"


@pytest.mark.req("FR-PREP-047")
def test_a_step_with_invalid_parameters_is_refused_with_its_position_in_the_recipe(
    inputs: dict[str, Relation],
) -> None:
    with pytest.raises(ValidationFailedError) as raised:
        compose(
            REGISTRY,
            [filter_step("aaaaaa", 1), s("bbbbbb", "fixture.limit", {"count": -1})],
            inputs,
        )
    assert [(p.path, p.code) for p in raised.value.problems] == [
        ("/steps/1/params/count", "too_small")
    ]


# --- Acceptance criterion 6: a code step between any two steps ----------------------------------


@pytest.mark.req("FR-CODE-007")
@pytest.mark.req("FR-PREP-047")
@pytest.mark.parametrize("position", [0, 1, 2, 3])
def test_a_code_step_can_be_placed_between_any_two_graphical_steps(
    position: int, extract: tuple[ExtractSource, Path], inputs: dict[str, Relation]
) -> None:
    root = extract[1]
    graphical = [
        s("aaaaaa", "fixture.project", {"columns": ["id", "grp", "label"]}),
        filter_step("bbbbbb", 2),
        s("cccccc", "fixture.sort", {"column": "id", "descending": True}),
    ]
    # `where id >= 0` changes nothing: the result is that of the graphical steps alone.
    code = sql_step("zzzzzz", "select id, grp, label from {input} where id >= 0")
    plain = run(compose(REGISTRY, graphical, inputs).plan, root)
    steps = [*graphical[:position], code, *graphical[position:]]
    assert run(compose(REGISTRY, steps, inputs).plan, root) == plain


@pytest.mark.req("FR-CODE-007")
def test_a_code_step_at_the_end_and_two_in_a_row_run(
    extract: tuple[ExtractSource, Path], inputs: dict[str, Relation]
) -> None:
    steps = [
        filter_step("aaaaaa", 4),
        sql_step("bbbbbb", "select id, label from {input} where id < 40 order by id"),
        sql_step("cccccc", "select id from {input} order by id desc limit 3"),
    ]
    composed = compose(REGISTRY, steps, inputs)
    assert run(composed.plan, extract[1]) == [(39,), (34,), (29,)]
    assert composed.columns == ("id",)
    assert composed.fully_pushable


@pytest.mark.req("FR-PREP-047")
def test_a_code_sql_step_is_refused_by_the_guard_with_the_field_named(
    inputs: dict[str, Relation],
) -> None:
    for code, reason in (
        ("drop table orders", "sql_not_a_select"),
        ("select * from read_csv('/etc/passwd')", "sql_file_or_network"),
        ("select id from {input}; select 1", "sql_multiple_statements"),
    ):
        with pytest.raises(ValidationFailedError) as raised:
            compose(REGISTRY, [filter_step("aaaaaa", 1), sql_step("bbbbbb", code)], inputs)
        assert [(p.path, p.code) for p in raised.value.problems] == [("/steps/1/code", reason)]


@pytest.mark.req("FR-PREP-047")
def test_a_code_step_needs_its_code_and_names_only_datasets_the_resolver_allows(
    extract: tuple[ExtractSource, Path], inputs: dict[str, Relation]
) -> None:
    with pytest.raises(ValidationFailedError) as raised:
        compose(REGISTRY, [s("aaaaaa", "code.sql")], inputs)
    assert [(p.path, p.code) for p in raised.value.problems] == [("/steps/0/code", "missing")]

    def resolver(name: str) -> Relation | None:
        if name == "customers":
            return Relation(Scan(source=extract[0]), COLUMNS)
        if name == "secret":
            raise PermissionDeniedError()
        return None

    ok = compose(
        REGISTRY,
        [sql_step("aaaaaa", "select id from customers where id < 2")],
        inputs,
        resolver=resolver,
    )
    assert run(ok.plan, extract[1]) == [(0,), (1,)]
    with pytest.raises(PermissionDeniedError):
        compose(REGISTRY, [sql_step("aaaaaa", "select id from secret")], inputs, resolver=resolver)
    with pytest.raises(ValidationFailedError) as raised:
        compose(REGISTRY, [sql_step("aaaaaa", "select id from customers")], inputs)
    assert raised.value.problems[0].code == "sql_unknown_dataset"


# --- Python steps: the cut --------------------------------------------------------------------


def python_step(identifier: str, code: str = "return df", **more: Any) -> dict[str, Any]:
    return s(identifier, "code.python", code=code, **more)


@pytest.mark.req("FR-PREP-047")
def test_a_python_step_cuts_the_plan_with_a_materialise_node_and_the_recipe_is_not_fully_pushable(
    inputs: dict[str, Relation],
) -> None:
    steps = [
        filter_step("aaaaaa", 1),
        python_step("bbbbbb", "df['x'] = 1\nreturn df"),
        s("cccccc", "fixture.limit", {"count": 3}),
    ]
    composed = compose(REGISTRY, steps, inputs)
    assert not composed.fully_pushable
    cut = composed.step_plans["s_bbbbbb"]
    assert isinstance(cut, Materialise)
    assert cut.purpose == "s_bbbbbb"
    assert cut.input == composed.step_plans["s_aaaaaa"]
    assert composed.python_jobs["s_bbbbbb"].code == "df['x'] = 1\nreturn df"
    assert composed.columns is None
    assert compose(REGISTRY, steps[:1], inputs).fully_pushable


@pytest.mark.req("FR-PREP-047")
def test_a_python_step_with_several_inputs_or_no_code_is_refused(
    inputs: dict[str, Relation],
) -> None:
    with pytest.raises(ValidationFailedError) as raised:
        compose(
            REGISTRY,
            [filter_step("aaaaaa", 1), python_step("bbbbbb", inputs=["orders", "s_aaaaaa"])],
            inputs,
        )
    assert [(p.path, p.code) for p in raised.value.problems] == [
        ("/steps/1/inputs", "several_inputs")
    ]
    with pytest.raises(ValidationFailedError) as raised:
        compose(REGISTRY, [s("aaaaaa", "code.python")], inputs)
    assert [(p.path, p.code) for p in raised.value.problems] == [("/steps/0/code", "missing")]


@pytest.mark.req("FR-PREP-047")
def test_a_sql_step_after_a_python_step_has_unknown_columns(
    inputs: dict[str, Relation],
) -> None:
    ok = compose(
        REGISTRY, [python_step("aaaaaa"), sql_step("bbbbbb", "select a from {input}")], inputs
    )
    assert ok.columns == ("a",)
    with pytest.raises(ValidationFailedError) as raised:
        compose(
            REGISTRY, [python_step("aaaaaa"), sql_step("bbbbbb", "select * from {input}")], inputs
        )
    assert raised.value.problems[0].path == "/steps/1/code"
    assert raised.value.problems[0].code == "sql_unknown_column"


@pytest.mark.req("FR-PREP-047")
def test_input_is_the_first_input_even_when_another_input_is_called_input(
    extract: tuple[ExtractSource, Path], tmp_path: Path
) -> None:
    second, _ = make_extract(tmp_path / "other", 7)
    inputs = {
        "orders": Relation(Scan(source=extract[0]), COLUMNS),
        "input": Relation(Scan(source=second), COLUMNS),
    }
    steps = [sql_step("aaaaaa", "select count(*) as n from {input}", inputs=["orders", "input"])]
    composed = compose(REGISTRY, steps, inputs)
    with locked_connection(extract[1]) as engine:
        engine.execute("select 1")
    assert "aggregate" in composed.plan.model_dump_json()
    # {input} reads the first of the step's inputs: the 60 rows of `orders`, not the 7 of `input`.
    assert str(extract[0].dataset_id) in composed.plan.model_dump_json()
    assert str(second.dataset_id) not in composed.plan.model_dump_json()
