# SPDX-License-Identifier: AGPL-3.0-or-later
"""Writing the Parquet files of one extract version into a staging folder (query-engine.md,
"Extracts": Zstandard, row groups of about one million rows, statistics on).

Files are written into a folder the storage layer owns and publishes whole, so nothing here
touches the key space.
"""

import os
import re
from collections.abc import Iterable, Iterator, Sequence
from pathlib import Path
from typing import Final

import duckdb
import pyarrow as pa  # type: ignore[import-untyped]  # pyarrow ships no type stubs
import pyarrow.parquet as pq  # type: ignore[import-untyped]  # pyarrow ships no type stubs
from datalab_common.errors import ValidationFailedError

ROW_GROUP_ROWS: Final = 1_000_000
# Five million rows a file, as in the S1 layout: an incremental build re-uses whole files.
ROWS_PER_FILE: Final = 5_000_000
COMPRESSION: Final = "zstd"


def part_name(number: int) -> str:
    return f"part-{number}.parquet"


PART = re.compile(r"part-(0|[1-9][0-9]*)\.parquet")


def part_number(name: str) -> int | None:
    found = PART.fullmatch(name)
    return int(found[1]) if found else None


def link_parts(base: Path, staging: Path, keep: Sequence[int]) -> None:
    """Hard-link the kept files of the previous version: no copy, the same inode."""
    for number in keep:
        source = base / part_name(number)
        if not source.is_file() or source.is_symlink():
            raise ValidationFailedError(f"the previous version has no part {number}")
        os.link(source, staging / part_name(number), follow_symlinks=False)


def _row_groups(
    batches: Iterable[pa.RecordBatch], schema: pa.Schema, size: int
) -> Iterator[pa.Table]:
    pending: list[pa.RecordBatch] = []
    rows = 0
    for batch in batches:
        if batch.schema != schema:
            raise ValueError("a batch does not have the schema of the stream")
        pending.append(batch)
        rows += batch.num_rows
        while rows >= size:
            table = pa.Table.from_batches(pending, schema=schema)
            yield table.slice(0, size)
            rest = table.slice(size)
            pending, rows = rest.to_batches(), rest.num_rows
    if rows:
        yield pa.Table.from_batches(pending, schema=schema)


def write_batches(
    staging: Path,
    schema: pa.Schema,
    batches: Iterable[pa.RecordBatch],
    *,
    first: int,
    row_group_rows: int = ROW_GROUP_ROWS,
    rows_per_file: int = ROWS_PER_FILE,
) -> list[int]:
    """Write a stream as parts `first`, `first + 1`, …, a new file after `rows_per_file` rows.
    A stream with no row still writes one file, so the version has the schema. Returns the part
    numbers written."""
    written: list[int] = []
    writer: pq.ParquetWriter | None = None
    in_file = 0
    try:
        for group in _row_groups(batches, schema, row_group_rows):
            if writer is None or in_file >= rows_per_file:
                if writer is not None:
                    writer.close()
                number = first + len(written)
                writer = pq.ParquetWriter(
                    staging / part_name(number),
                    schema,
                    compression=COMPRESSION,
                    write_statistics=True,
                )
                written.append(number)
                in_file = 0
            writer.write_table(group, row_group_size=row_group_rows)
            in_file += group.num_rows
        if writer is None:
            writer = pq.ParquetWriter(
                staging / part_name(first), schema, compression=COMPRESSION, write_statistics=True
            )
            written.append(first)
    finally:
        if writer is not None:
            writer.close()
    return written


def copy_plan(
    engine: duckdb.DuckDBPyConnection,
    sql: str,
    staging: Path,
    *,
    number: int,
    row_group_rows: int = ROW_GROUP_ROWS,
) -> None:
    """Write the result of a plan's SQL as one part, DuckDB's `COPY … TO` (here its relation
    form, which takes the target as a value). The SQL is the planner's, never a user's text."""
    engine.sql(sql).write_parquet(
        str(staging / part_name(number)), compression=COMPRESSION, row_group_size=row_group_rows
    )
