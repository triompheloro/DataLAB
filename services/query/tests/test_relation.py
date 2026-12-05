# SPDX-License-Identifier: AGPL-3.0-or-later
"""The plan turned into DuckDB operations, run in process on generated Parquet."""

import uuid
from pathlib import Path

import duckdb
import pytest
from datalab_common.errors import PermissionDeniedError, ValidationFailedError
from datalab_query.planner.plan import (
    And,
    Column,
    Compare,
    ConnectorSource,
    Distinct,
    ExtractSource,
    Filter,
    IsNull,
    Join,
    Limit,
    Literal,
    Materialise,
    Not,
    Or,
    PlanNode,
    Project,
    ProjectItem,
    Scan,
    Sort,
    SortKey,
)
from datalab_query.sqlgen.relation import build

from .helpers import make_extract, scan


def rows(
    connection: duckdb.DuckDBPyConnection, plan: PlanNode, root: Path
) -> list[tuple[object, ...]]:
    return build(connection, plan, root).fetchall()


@pytest.fixture
def connection() -> duckdb.DuckDBPyConnection:
    return duckdb.connect(":memory:", config={"threads": 1})


@pytest.mark.req("NFR-PERF-013")
def test_scan_filter_project_and_sort_give_the_expected_rows(
    connection: duckdb.DuckDBPyConnection, storage: Path
) -> None:
    source, _ = make_extract(storage, 100)
    predicate = And(
        operands=(
            Compare(op="eq", left=Column(name="grp"), right=Literal(value=2)),
            Or(
                operands=(
                    Compare(op="lt", left=Column(name="id"), right=Literal(value=20)),
                    Compare(op="ge", left=Column(name="id"), right=Literal(value=95)),
                )
            ),
            Not(operand=IsNull(operand=Column(name="label"))),
        )
    )
    plan = Sort(
        input=Project(
            input=Filter(input=scan(source), predicate=predicate),
            items=(ProjectItem(expression=Column(name="id"), alias="key"),),
        ),
        keys=(SortKey(expression=Column(name="key"), descending=True),),
    )
    assert rows(connection, plan, storage) == [(97,), (17,), (12,), (7,), (2,)]


@pytest.mark.req("NFR-PERF-013")
def test_limit_and_distinct(connection: duckdb.DuckDBPyConnection, storage: Path) -> None:
    source, _ = make_extract(storage, 50)
    distinct = Distinct(
        input=Sort(input=scan(source, "grp"), keys=(SortKey(expression=Column(name="grp")),))
    )
    assert sorted(rows(connection, distinct, storage)) == [(0,), (1,), (2,), (3,), (4,)]
    window = Limit(
        input=Sort(input=scan(source, "id"), keys=(SortKey(expression=Column(name="id")),)),
        count=3,
        offset=10,
    )
    assert rows(connection, window, storage) == [(10,), (11,), (12,)]


@pytest.mark.req("NFR-PERF-013")
def test_a_literal_is_a_value_never_sql(
    connection: duckdb.DuckDBPyConnection, storage: Path
) -> None:
    source, _ = make_extract(storage, 10)
    hostile = "x') OR 1=1 --"
    plan = Filter(
        input=scan(source),
        predicate=Compare(op="eq", left=Column(name="label"), right=Literal(value=hostile)),
    )
    assert rows(connection, plan, storage) == []


@pytest.mark.req("NFR-PERF-013")
def test_a_scan_outside_the_extracts_of_its_own_version_is_refused(
    connection: duckdb.DuckDBPyConnection, storage: Path
) -> None:
    source, _ = make_extract(storage, 10)
    for key in (
        "uploads/ws/upload/original",
        f"extracts/{uuid.uuid4()}/1/part-0.parquet",  # another dataset
        f"extracts/{source.dataset_id}/2/part-0.parquet",  # another version
        f"extracts/{source.dataset_id}/1/../../x/part-0.parquet",
        "/etc/passwd",
    ):
        hostile = ExtractSource(dataset_id=source.dataset_id, version=1, files=(key,))
        with pytest.raises(PermissionDeniedError):
            build(connection, Scan(source=hostile), storage)


@pytest.mark.req("NFR-PERF-013")
def test_a_symbolic_link_inside_the_extract_folder_is_refused(
    connection: duckdb.DuckDBPyConnection, storage: Path, tmp_path: Path
) -> None:
    source, _ = make_extract(storage, 10)
    outside = tmp_path / "secret.parquet"
    (storage / source.files[0]).rename(outside)
    (storage / source.files[0]).symlink_to(outside)
    with pytest.raises(PermissionDeniedError):
        build(connection, Scan(source=source), storage)


@pytest.mark.req("NFR-PERF-013")
def test_nodes_not_generated_yet_are_refused_by_name(
    connection: duckdb.DuckDBPyConnection, storage: Path
) -> None:
    source, _ = make_extract(storage, 10)
    for plan in (
        Scan(source=ConnectorSource(stream_id="s")),
        Materialise(input=scan(source), purpose="python-step"),
        Join(
            left=scan(source),
            right=scan(source),
            kind="inner",
            on=Compare(op="eq", left=Column(name="id"), right=Column(name="id")),
        ),
    ):
        with pytest.raises(ValidationFailedError):
            build(connection, plan, storage)
