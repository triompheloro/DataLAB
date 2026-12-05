# SPDX-License-Identifier: AGPL-3.0-or-later
"""The format of an extract version and its build from a plan (WP-M2-02; query-engine.md,
"Extracts")."""

import uuid
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import duckdb
import pyarrow as pa  # type: ignore[import-untyped]  # pyarrow ships no type stubs
import pyarrow.parquet as pq  # type: ignore[import-untyped]  # pyarrow ships no type stubs
import pytest
from datalab_common.errors import ValidationFailedError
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


@pytest.mark.req("FR-PREP-065")
async def test_a_plan_with_kept_files_must_have_the_schema_of_the_kept_files(
    store: tuple[ExtractStore, Memory], tmp_path: Path
) -> None:
    extract, _ = store
    dataset = uuid.uuid4()
    base = "select i::bigint as id, i::varchar as s from range(10) t(i)"
    with duckdb.connect(":memory:") as engine:
        await extract.build_from_plan(dataset, engine, base)
        same = "select i::bigint as id, i::varchar as s from range(10, 20) t(i)"
        assert (await extract.build_from_plan(dataset, engine, same, keep=(0,))).row_count == 20
        for other in (
            "select i::bigint as id, i::varchar as s, 1 as extra from range(5) t(i)",
            "select i::varchar as id, i::varchar as s from range(5) t(i)",  # VARCHAR for BIGINT
            "select i::integer as id, i::varchar as s from range(5) t(i)",  # int for bigint
        ):
            with pytest.raises(ValidationFailedError):
                await extract.build_from_plan(dataset, engine, other, keep=(0,))


@pytest.mark.req("FR-PREP-063")
async def test_a_column_name_with_a_nul_character_is_refused(
    store: tuple[ExtractStore, Memory], tmp_path: Path
) -> None:
    extract, registry = store
    dataset = uuid.uuid4()
    data = pa.table({"a\0": [1, 2], "a": [7, 7]})
    with pytest.raises(ValidationFailedError):
        await extract.build_from_batches(dataset, data.schema, data.to_batches())
    assert registry.versions == []
    assert not (tmp_path / "extracts").exists()


@pytest.mark.req("FR-PREP-063")
async def test_statistics_of_nan_nulls_timestamps_and_decimals(
    store: tuple[ExtractStore, Memory],
) -> None:
    extract, registry = store
    data = pa.table(
        {
            "f": pa.array([1.5, float("nan"), None, -2.0], pa.float64()),
            "nothing": pa.array([None, None, None, None], pa.int64()),
            "t": pa.array(
                [datetime(2025, 3, 1, 12, tzinfo=UTC), None, datetime(2024, 1, 1, tzinfo=UTC)] * 1
                + [datetime(2025, 3, 1, 12, tzinfo=UTC)],
                pa.timestamp("us", tz="UTC"),
            ),
            "d": pa.array(
                [Decimal("1.10"), Decimal("-0.05"), None, Decimal("1.10")], pa.decimal128(10, 2)
            ),
        }
    )
    await extract.build_from_batches(uuid.uuid4(), data.schema, data.to_batches())
    columns = registry.versions[0].statistics["columns"]
    assert columns["f"]["min"] == "-2.0"
    assert columns["f"]["max"] == "nan"  # NaN sorts last in DuckDB, as a value
    assert (columns["f"]["distinct"], columns["f"]["null_count"]) == (3, 1)
    assert columns["nothing"] == {
        "type": "BIGINT",
        "distinct": 0,
        "null_count": 4,
        "min": None,
        "max": None,
    }
    assert columns["t"]["min"] == "2024-01-01 00:00:00+00"
    assert columns["t"]["max"] == "2025-03-01 12:00:00+00"
    assert (columns["d"]["min"], columns["d"]["max"], columns["d"]["distinct"]) == (
        "-0.05",
        "1.10",
        2,
    )
