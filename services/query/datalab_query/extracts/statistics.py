# SPDX-License-Identifier: AGPL-3.0-or-later
"""Statistics stored with an extract version (query-engine.md, "Extracts").

Row count, and per column the distinct count, the minimum, the maximum and the null count, all
exact: computed by DuckDB over the version's files, never estimated. Minimum and maximum are
written as text in DuckDB's own rendering of the value (a number or a date keeps every digit);
a column of a nested type has no order and no minimum or maximum.
"""

from collections.abc import Sequence
from typing import Any, Final

import duckdb
from datalab_common.errors import ValidationFailedError

NESTED: Final = ("STRUCT", "MAP", "UNION")


def _quote(name: str) -> str:
    """A column name as a DuckDB identifier (any length, unlike PostgreSQL's)."""
    if "\0" in name:
        raise ValidationFailedError("a column name has no NUL character")
    return '"' + name.replace('"', '""') + '"'


def _ordered(type_name: str) -> bool:
    return not (type_name.startswith(NESTED) or type_name.endswith("]"))


def compute(
    engine: duckdb.DuckDBPyConnection, files: Sequence[str]
) -> tuple[list[dict[str, str]], dict[str, Any]]:
    """The schema (`[{name, type}]`) and statistics of Parquet files, read by path."""
    # Dates and times render the same on every server: in UTC.
    engine.execute("SET TimeZone = 'UTC'")
    source = engine.read_parquet(list(files))
    columns = [
        (str(name), str(kind)) for name, kind in zip(source.columns, source.types, strict=True)
    ]
    selects = ["count(*)"]
    for name, kind in columns:
        quoted = _quote(name)
        selects.append(f"count(DISTINCT {quoted})")
        selects.append(f"count(*) - count({quoted})")
        selects.append(f"min({quoted})::VARCHAR" if _ordered(kind) else "NULL::VARCHAR")
        selects.append(f"max({quoted})::VARCHAR" if _ordered(kind) else "NULL::VARCHAR")
    # An aggregate without grouping always returns exactly one row.
    (row,) = source.aggregate(", ".join(selects)).fetchall()
    statistics: dict[str, Any] = {"row_count": int(row[0]), "columns": {}}
    for index, (name, kind) in enumerate(columns):
        distinct, nulls, low, high = row[1 + 4 * index : 5 + 4 * index]
        statistics["columns"][name] = {
            "type": kind,
            "distinct": int(distinct),
            "null_count": int(nulls),
            "min": low,
            "max": high,
        }
    return [{"name": name, "type": kind} for name, kind in columns], statistics
