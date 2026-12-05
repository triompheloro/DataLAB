# SPDX-License-Identifier: AGPL-3.0-or-later
"""Generated Parquet extracts and request builders for the tests."""

import random
import uuid
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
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
    Columns: id (dense, increasing), grp (id % 5), value (id / 2), label; `wide` adds a 48
    character random text column (fixed seed) so that sorting it exceeds a small budget."""
    dataset = uuid.uuid4()
    columns: dict[str, pa.Array] = {
        "id": pa.array(range(rows), pa.int64()),
        "grp": pa.array([i % 5 for i in range(rows)], pa.int64()),
        "value": pa.array([i / 2 for i in range(rows)], pa.float64()),
        "label": pa.array([f"row-{i}" for i in range(rows)], pa.string()),
    }
    if wide:
        text = random.Random(7).randbytes(rows * 24).hex()
        columns["noise"] = pa.array([text[i * 48 : (i + 1) * 48] for i in range(rows)])
    key = extract_part(dataset, version, 0)
    path = root / key
    path.parent.mkdir(parents=True)
    pq.write_table(pa.table(columns), path, row_group_size=50_000)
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
