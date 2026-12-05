# SPDX-License-Identifier: AGPL-3.0-or-later
"""Parquet files: checked and written again with the types of the platform (FR-PREP-001).

A Parquet file from a user is hostile like any other: it is read here, in the sandbox, by batches,
and what leaves is a new file of the six column types. A column of another type (a decimal, a
nested value, a binary, a time zone) is refused by name, not converted by guessing.
"""

from pathlib import Path
from typing import Any, Final

import pyarrow as pa  # type: ignore[import-untyped]  # pyarrow ships no type stubs
import pyarrow.compute as pc  # type: ignore[import-untyped]  # pyarrow ships no type stubs
import pyarrow.parquet as pq  # type: ignore[import-untyped]  # pyarrow ships no type stubs

from datalab_parser import limits
from datalab_parser.errors import ParseError
from datalab_parser.table import COMPRESSION, Table, json_cell, unique_names
from datalab_parser.values import ARROW

MAGIC: Final = b"PAR1"


def _type_of(arrow: pa.DataType, name: str) -> str:
    if pa.types.is_boolean(arrow):
        return "boolean"
    if pa.types.is_integer(arrow) and not pa.types.is_uint64(arrow):
        return "integer"
    if pa.types.is_floating(arrow):
        return "float"
    if pa.types.is_date32(arrow) or pa.types.is_date64(arrow):
        return "date"
    if pa.types.is_timestamp(arrow) and arrow.tz is None:
        return "datetime"
    if pa.types.is_string(arrow) or pa.types.is_large_string(arrow):
        return "text"
    raise ParseError("unsupported_type", f"the column type {arrow} is not supported", column=name)


def _cast(column: Any, kind: str, name: str, row_offset: int) -> Any:
    target = ARROW[kind]
    if column.type == target:
        return column
    try:
        return pc.cast(column, target, safe=True)
    except pa.ArrowInvalid:
        raise ParseError(
            "invalid_value", f"a value does not fit {kind}", row=row_offset + 1, column=name
        ) from None


def parse(path: Path, output: Path | None, *, sample: int | None) -> Table:
    try:
        parquet = pq.ParquetFile(str(path))
    except pa.ArrowException, OSError, ValueError:
        raise ParseError("invalid_parquet", "the file is not a valid Parquet file") from None
    names_in = [field.name for field in parquet.schema_arrow]
    warnings: list[dict[str, object]] = []
    names = unique_names(names_in, warnings)
    kinds = [_type_of(field.type, field.name) for field in parquet.schema_arrow]
    schema = pa.schema([pa.field(n, ARROW[k]) for n, k in zip(names, kinds, strict=True)])
    writer: Any = pq.ParquetWriter(str(output), schema, compression=COMPRESSION) if output else None
    preview: list[list[object]] = []
    rows = 0
    complete = True
    try:
        for batch in parquet.iter_batches(batch_size=limits.BATCH_ROWS):
            if sample is not None and rows >= sample:
                complete = False
                break
            if rows + batch.num_rows > limits.MAX_ROWS:
                raise ParseError("too_many_rows", f"more than {limits.MAX_ROWS} rows")
            columns = [_cast(batch.column(i), kinds[i], names[i], rows) for i in range(len(kinds))]
            table = pa.Table.from_arrays(columns, schema=schema)
            if writer is not None:
                writer.write_table(table)
            for index in range(min(table.num_rows, limits.PREVIEW_ROWS - len(preview))):
                preview.append(
                    [json_cell(table.column(c)[index].as_py()) for c in range(len(names))]
                )
            rows += batch.num_rows
        if writer is not None and rows == 0:
            writer.write_table(schema.empty_table())
    except pa.ArrowException, OSError:
        raise ParseError("invalid_parquet", "the file is not a valid Parquet file") from None
    finally:
        if writer is not None:
            writer.close()
    return Table(
        [{"name": n, "type": k} for n, k in zip(names, kinds, strict=True)],
        preview,
        rows,
        complete,
        warnings,
    )
