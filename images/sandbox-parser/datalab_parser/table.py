# SPDX-License-Identifier: AGPL-3.0-or-later
"""From rows to a typed table: the one path every row-based format takes (FR-PREP-001, -002).

A format gives a `Source`: the column names and a way to read the data rows, as many times as
needed. The first pass reads every row to find each column's type (a column's type depends on all
of its values); the second converts every value exactly and writes Parquet, in batches. In
`inspect` mode only a sample of rows is read and nothing is written.
"""

import datetime
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

import pyarrow as pa  # type: ignore[import-untyped]  # pyarrow ships no type stubs
import pyarrow.parquet as pq  # type: ignore[import-untyped]  # pyarrow ships no type stubs

from datalab_parser import limits
from datalab_parser.errors import ParseError
from datalab_parser.values import ARROW, TYPES, Inferrer, convert

Rows = Callable[[], Iterator[tuple[int, list[object]]]]
COMPRESSION: Final = "zstd"


@dataclass
class Source:
    names: list[str]
    rows: Rows
    # Text cells are read for what they contain (a delimited file), or are text (Excel, JSON).
    texts: bool
    integral_floats: bool = False
    warnings: list[dict[str, object]] = field(default_factory=list)
    # Warnings only known once the rows have been read.
    after: Callable[[], list[dict[str, object]]] | None = None


@dataclass
class Table:
    columns: list[dict[str, str]]
    preview: list[list[object]]
    row_count: int
    complete: bool
    warnings: list[dict[str, object]]


def unique_names(raw: list[str], warnings: list[dict[str, object]]) -> list[str]:
    """Names for columns: an empty one becomes `column_<n>`, a repeated one gets `_2`, `_3`…"""
    if len(raw) > limits.MAX_COLUMNS:
        raise ParseError("too_many_columns", f"more than {limits.MAX_COLUMNS} columns")
    names: list[str] = []
    taken: set[str] = set()
    renamed = 0
    for position, name in enumerate(raw, start=1):
        base = name.replace("\x00", "")[: limits.MAX_NAME_CHARACTERS] or f"column_{position}"
        candidate, counter = base, 1
        while candidate in taken:
            counter += 1
            candidate = f"{base}_{counter}"[: limits.MAX_NAME_CHARACTERS + 8]
        renamed += candidate != name
        taken.add(candidate)
        names.append(candidate)
    if renamed:
        warnings.append({"code": "renamed_columns", "count": renamed})
    return names


def json_cell(value: object) -> object:
    if isinstance(value, datetime.datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, datetime.date):
        return value.isoformat()
    if isinstance(value, str) and len(value) > limits.PREVIEW_CELL_CHARACTERS:
        return value[: limits.PREVIEW_CELL_CHARACTERS] + "…"
    return value


def _preview_size(rows: list[list[object]]) -> int:
    return sum(len(str(cell)) + 2 for row in rows for cell in row)


def read_types(
    source: Source, wanted: dict[str, str], sample: int | None
) -> tuple[list[str], int, bool, list[dict[str, object]]]:
    """The type of every column, the number of rows read, whether the whole source was read,
    and the warnings about columns that mixed kinds."""
    unknown = sorted(set(wanted) - set(source.names))
    if unknown:
        raise ParseError("unknown_column", "a column type names a column the file does not have")
    inferrers = [Inferrer(texts=source.texts) for _ in source.names]
    count = 0
    complete = True
    for _, cells in source.rows():
        if sample is not None and count >= sample:
            complete = False
            break
        if count >= limits.MAX_ROWS:
            raise ParseError("too_many_rows", f"more than {limits.MAX_ROWS} rows")
        for inferrer, cell in zip(inferrers, cells, strict=True):
            inferrer.add(cell)
        count += 1
    types: list[str] = []
    mixed: list[str] = []
    for name, inferrer in zip(source.names, inferrers, strict=True):
        found, was_mixed = inferrer.result(integral_floats=source.integral_floats)
        types.append(wanted.get(name, found))
        if was_mixed and name not in wanted:
            mixed.append(name)
    warnings: list[dict[str, object]] = (
        [{"code": "mixed_types", "columns": mixed[:20], "count": len(mixed)}] if mixed else []
    )
    return types, count, complete, warnings


def build(
    source: Source,
    wanted: dict[str, str],
    *,
    output: Path | None,
    sample: int | None,
) -> Table:
    """Type the columns, convert every value and, with `output`, write the Parquet file."""
    for name, kind in wanted.items():
        if kind not in TYPES:
            raise ParseError("invalid_option", "unknown column type", column=name)
    types, total, complete, warnings = read_types(source, wanted, sample)
    schema = pa.schema([pa.field(n, ARROW[t]) for n, t in zip(source.names, types, strict=True)])
    writer: Any = None
    if output is not None:
        writer = pq.ParquetWriter(str(output), schema, compression=COMPRESSION)
    try:
        preview = _convert_all(source, types, total, schema, writer)
    finally:
        if writer is not None:
            writer.close()
    columns = [{"name": n, "type": t} for n, t in zip(source.names, types, strict=True)]
    late = source.after() if source.after is not None else []
    return Table(columns, preview, total, complete, source.warnings + warnings + late)


def _convert_all(
    source: Source, types: list[str], total: int, schema: pa.Schema, writer: Any
) -> list[list[object]]:
    """The second pass: every value converted exactly; the batches written; the first rows."""
    preview: list[list[object]] = []
    batch: list[list[object]] = [[] for _ in source.names]
    in_batch = 0
    done = 0
    written = False
    # Wide tables take smaller batches: a batch holds about a million cells.
    size = max(1, min(limits.BATCH_ROWS, 1_000_000 // max(1, len(source.names))))
    for row, cells in source.rows():
        if done >= total:
            break
        done += 1
        converted = [
            convert(cell, kind, row=row, column=name)
            for cell, kind, name in zip(cells, types, source.names, strict=True)
        ]
        if len(preview) < limits.PREVIEW_ROWS and _preview_size(preview) < limits.PREVIEW_BYTES:
            preview.append([json_cell(value) for value in converted])
        if writer is None:
            continue
        for column, value in zip(batch, converted, strict=True):
            column.append(value)
        in_batch += 1
        if in_batch >= size:
            _flush(writer, schema, batch)
            batch, in_batch, written = [[] for _ in source.names], 0, True
    if writer is not None and (in_batch or not written):
        _flush(writer, schema, batch)
    return preview


def _flush(writer: Any, schema: pa.Schema, batch: list[list[object]]) -> None:
    if not batch or not batch[0]:
        # An empty table still has its schema in the file.
        writer.write_table(schema.empty_table())
        return
    arrays = [
        pa.array(values, type=field.type) for values, field in zip(batch, schema, strict=True)
    ]
    writer.write_table(pa.Table.from_arrays(arrays, schema=schema))
