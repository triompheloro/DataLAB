# SPDX-License-Identifier: AGPL-3.0-or-later
"""Generated Parquet extracts and request builders for the tests."""

import uuid
from pathlib import Path

import duckdb
from datalab_common.layout import extract_part
from datalab_common.query_context import QueryContext
from datalab_query.planner.plan import (
    Column,
    ExtractSource,
    PlanNode,
    QueryRequest,
    Scan,
    Sort,
    SortKey,
)

USER = uuid.UUID("00000000-0000-4000-8000-000000000001")
OTHER_USER = uuid.UUID("00000000-0000-4000-8000-000000000002")
WORKSPACE = uuid.UUID("00000000-0000-4000-8000-0000000000aa")


def context(user: uuid.UUID = USER) -> QueryContext:
    return QueryContext(user_id=user, workspace_id=WORKSPACE)


def make_extract(
    root: Path, rows: int, *, version: int = 1, wide: bool = False
) -> tuple[ExtractSource, int]:
    """Write one generated Parquet part under `root`, return its source and the row count.
    Columns: id (dense, increasing), grp (id % 5), value (id / 2), label; `wide` adds `noise`,
    the MD5 of the id (deterministic, incompressible), so that sorting it takes a while."""
    dataset = uuid.uuid4()
    key = extract_part(dataset, version, 0)
    path = root / key
    path.parent.mkdir(parents=True)
    narrow = "select i::bigint as id, (i % 5)::bigint as grp, (i / 2)::double as value, "
    wide_query = narrow + "('row-' || i) as label, md5(i::varchar) as noise from range(?) t(i)"
    narrow_query = narrow + "('row-' || i) as label from range(?) t(i)"
    with duckdb.connect(":memory:", config={"threads": 2}) as engine:
        engine.sql(wide_query if wide else narrow_query, params=[rows]).to_parquet(
            str(path), row_group_size=100_000
        )
    return ExtractSource(dataset_id=dataset, version=version, files=(key,)), rows


def scan(source: ExtractSource, *columns: str) -> Scan:
    return Scan(source=source, columns=columns or None)


def request(
    plan: PlanNode, *, user: uuid.UUID = USER, query_id: uuid.UUID | None = None, **options: object
) -> QueryRequest:
    return QueryRequest(
        query_id=query_id or uuid.uuid4(),
        context=context(user),
        plan=plan,
        **options,  # type: ignore[arg-type]
    )


def sort_by_noise(source: ExtractSource) -> Sort:
    """A sort of the whole wide column: it needs memory or spill proportional to the data."""
    return Sort(input=scan(source, "id", "noise"), keys=(SortKey(expression=Column(name="noise")),))
