# SPDX-License-Identifier: AGPL-3.0-or-later
"""The format of an extract version and its build from a plan (WP-M2-02; query-engine.md,
"Extracts")."""

import uuid
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path

import duckdb
import pyarrow as pa  # type: ignore[import-untyped]  # pyarrow ships no type stubs
import pyarrow.parquet as pq  # type: ignore[import-untyped]  # pyarrow ships no type stubs
import pytest
from datalab_common.storage import LocalStorage
from datalab_query.extracts.store import ExtractStore, NewVersion

pytestmark = pytest.mark.anyio


class Memory:
    """A registry in memory: enough for the format, which does not depend on the database."""

    def __init__(self) -> None:
        self.versions: list[NewVersion] = []

    async def current(self, dataset_id: uuid.UUID) -> int | None:
        return len(self.versions) or None

    async def switch(
        self,
        dataset_id: uuid.UUID,
        version: NewVersion,
        *,
        expected: int | None,
        publish: Callable[[int], Awaitable[str]],
    ) -> int:
        await publish(len(self.versions) + 1)
        self.versions.append(version)
        return len(self.versions)

    async def release(self, dataset_id: uuid.UUID, *, everything: bool) -> list[int]:
        return []

    async def sweep(
        self,
        dataset_id: uuid.UUID,
        present: Sequence[int],
        remove: Callable[[int], Awaitable[None]],
    ) -> int:
        return 0


@pytest.fixture
def store(tmp_path: Path) -> tuple[ExtractStore, Memory]:
    registry = Memory()
    return ExtractStore(
        LocalStorage(tmp_path), registry, row_group_rows=1000, rows_per_file=2000
    ), registry


@pytest.mark.req("FR-PREP-063")
async def test_a_version_is_zstandard_parquet_in_row_groups_with_statistics(
    store: tuple[ExtractStore, Memory], tmp_path: Path
) -> None:
    extract, _ = store
    dataset = uuid.uuid4()
    data = pa.table({"id": list(range(4500)), "v": [i % 9 for i in range(4500)]})
    await extract.build_from_batches(dataset, data.schema, data.to_batches(max_chunksize=700))
    files = sorted((tmp_path / "extracts" / str(dataset) / "1").iterdir())
    assert [file.name for file in files] == ["part-0.parquet", "part-1.parquet", "part-2.parquet"]
    groups: list[int] = []
    for file in files:
        meta = pq.ParquetFile(file).metadata
        groups.extend(meta.row_group(i).num_rows for i in range(meta.num_row_groups))
        column = meta.row_group(0).column(0)
        assert column.compression == "ZSTD"
        assert column.is_stats_set
        assert column.statistics.has_min_max
    assert groups == [1000, 1000, 1000, 1000, 500]


@pytest.mark.req("FR-PREP-063")
async def test_a_version_is_built_from_a_plan_with_copy_to(
    store: tuple[ExtractStore, Memory], tmp_path: Path
) -> None:
    extract, registry = store
    dataset = uuid.uuid4()
    with duckdb.connect(":memory:") as engine:
        built = await extract.build_from_plan(
            dataset, engine, "select i::bigint as id, (i % 3)::bigint as g from range(2500) t(i)"
        )
    assert built.row_count == 2500
    file = tmp_path / "extracts" / str(dataset) / "1" / "part-0.parquet"
    meta = pq.ParquetFile(file).metadata
    assert meta.num_rows == 2500
    assert meta.row_group(0).column(0).compression == "ZSTD"
    assert registry.versions[0].statistics["columns"]["g"]["distinct"] == 3
    assert [column["name"] for column in registry.versions[0].schema] == ["id", "g"]
