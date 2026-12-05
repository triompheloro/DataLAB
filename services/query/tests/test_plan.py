# SPDX-License-Identifier: AGPL-3.0-or-later
import uuid

import pytest
from datalab_query.planner.plan import (
    Aggregate,
    And,
    Column,
    Compare,
    ConnectorSource,
    Distinct,
    ExtractSource,
    Filter,
    Join,
    Limit,
    Literal,
    Materialise,
    Measure,
    PlanNode,
    Project,
    ProjectItem,
    Scan,
    Union,
    Values,
    Window,
    parse_plan,
)
from pydantic import ValidationError

DATASET = uuid.UUID("00000000-0000-4000-8000-000000000010")
SOURCE = ExtractSource(
    dataset_id=DATASET, version=3, files=(f"extracts/{DATASET}/3/part-0.parquet",)
)


def scan() -> Scan:
    return Scan(source=SOURCE, columns=("id", "grp"))


@pytest.mark.req("NFR-PERF-013")
def test_the_plan_vocabulary_round_trips_through_json() -> None:
    plan: PlanNode = Limit(
        input=Distinct(
            input=Project(
                input=Filter(
                    input=scan(),
                    predicate=And(
                        operands=(
                            Compare(op="gt", left=Column(name="id"), right=Literal(value=3)),
                            Compare(op="eq", left=Column(name="grp"), right=Literal(value="a")),
                        )
                    ),
                ),
                items=(ProjectItem(expression=Column(name="id"), alias="id"),),
            )
        ),
        count=5,
        offset=2,
    )
    assert parse_plan(plan.model_dump_json()) == plan


@pytest.mark.req("NFR-PERF-013")
def test_every_node_of_the_vocabulary_can_be_built() -> None:
    other = Scan(source=ConnectorSource(stream_id="stream-1"), columns=("id",))
    nodes: list[PlanNode] = [
        Join(
            left=scan(),
            right=other,
            kind="semi",
            on=Compare(op="eq", left=Column(name="id"), right=Column(name="id")),
        ),
        Aggregate(
            input=scan(),
            group_by=(Column(name="grp"),),
            measures=(Measure(function="count", alias="n"),),
        ),
        Union(inputs=(scan(), scan()), distinct=False),
        Values(columns=("a",), rows=((1,), (2,))),
        Materialise(input=scan(), purpose="python-step"),
    ]
    for node in nodes:
        assert parse_plan(node.model_dump_json()) == node


@pytest.mark.req("NFR-PERF-013")
@pytest.mark.parametrize(
    "document",
    [
        '{"node": "drop_table"}',
        '{"node": "scan", "source": {"kind": "extract", "dataset_id": "x", "version": 1}}',
        '{"node": "limit", "count": -1, "input": {"node": "scan",'
        ' "source": {"kind": "connector", "stream_id": "s"}}}',
        "not json",
    ],
)
def test_a_document_outside_the_vocabulary_is_refused(document: str) -> None:
    with pytest.raises(ValidationError):
        parse_plan(document)


@pytest.mark.req("NFR-PERF-013")
def test_a_window_is_bounded() -> None:
    assert Window(offset=0, limit=100).limit == 100
    for bad in (
        {"offset": -1, "limit": 10},
        {"offset": 0, "limit": 0},
        {"offset": 0, "limit": 10**9},
    ):
        with pytest.raises(ValidationError):
            Window(**bad)


@pytest.mark.req("NFR-PERF-013")
@pytest.mark.parametrize("value", [float("inf"), float("-inf"), float("nan")])
def test_a_non_finite_number_is_not_a_value_of_a_plan(value: float) -> None:
    with pytest.raises(ValidationError):
        Literal(value=value)
    with pytest.raises(ValidationError):
        Values(columns=("a",), rows=((value,),))
