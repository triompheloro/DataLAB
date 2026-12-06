# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the expression tests share: a small extract written from Python values, an expression
compiled by the Rust crate (`datalab_core`) and run through the plan generator and DuckDB."""

import datetime
import decimal
import json
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import datalab_core
import duckdb
import pyarrow as pa  # type: ignore[import-untyped]  # pyarrow ships no type stubs
import pyarrow.parquet as pq  # type: ignore[import-untyped]  # pyarrow ships no type stubs
from datalab_common.layout import extract_part
from datalab_query.planner.plan import (
    Column,
    ExtractSource,
    Project,
    ProjectItem,
    Scan,
    Sort,
    SortKey,
)
from datalab_query.planner.plan import Expression as PlanExpression
from datalab_query.sqlgen.expressions import QueryWarning, UserFacts
from datalab_query.sqlgen.relation import build_checked
from pydantic import TypeAdapter

ARROW = {
    "integer": pa.int64(),
    "number": pa.float64(),
    "decimal": pa.decimal128(18, 3),
    "text": pa.string(),
    "boolean": pa.bool_(),
    "date": pa.date32(),
    "datetime": pa.timestamp("us", tz="UTC"),
    "time": pa.time64("us"),
}
# A column: its language type and its values, None being the empty value.
Columns = dict[str, tuple[str, list[Any]]]
_EXPRESSION = TypeAdapter(PlanExpression)


def write_table(root: Path, columns: Columns) -> ExtractSource:
    dataset = uuid.uuid4()
    key = extract_part(dataset, 1, 0)
    path = root / key
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = len(next(iter(columns.values()))[1])
    arrays = {"_row": pa.array(range(rows), pa.int64())}
    for name, (kind, values) in columns.items():
        arrays[name] = pa.array(values, ARROW[kind])
    pq.write_table(pa.table(arrays), path)
    return ExtractSource(dataset_id=dataset, version=1, files=(key,))


def schema_of(columns: Columns, name: str = "T") -> str:
    return json.dumps(
        {
            "datasets": [
                {
                    "name": name,
                    "columns": [{"name": c, "type": kind} for c, (kind, _) in columns.items()],
                }
            ]
        }
    )


@dataclass(frozen=True)
class Outcome:
    values: list[Any]
    warnings: dict[str, int]
    type: str


def compile_plan(expression: str, columns: Columns) -> tuple[PlanExpression, str]:
    """The plan expression of `expression`, and its type; raises AssertionError with the
    diagnostics when the Rust compiler refuses it."""
    text = datalab_core.compile_expression(expression, schema_of(columns), "T")
    result = json.loads(text)
    assert result["ok"], result["diagnostics"]
    return _EXPRESSION.validate_python(result["plan"]), result["type"]


def run_plan(
    root: Path,
    source: ExtractSource,
    expression: PlanExpression,
    user: UserFacts | None = None,
    connection: duckdb.DuckDBPyConnection | None = None,
    now: datetime.datetime | None = None,
) -> tuple[list[Any], list[QueryWarning]]:
    plan = Sort(
        input=Project(
            input=Scan(source=source),
            items=(
                ProjectItem(expression=Column(name="_row"), alias="_row"),
                ProjectItem(expression=expression, alias="result"),
            ),
        ),
        keys=(SortKey(expression=Column(name="_row")),),
    )
    engine = connection or duckdb.connect(":memory:", config={"threads": 1})
    built = build_checked(engine, plan, root, user, now=now)
    # Arrow, so that an instant comes back as a time zone aware value without a time zone module.
    table = built.relation.to_arrow_table()
    # An instant comes back in the time zone of the session: in UTC it is the same value, and
    # unambiguous (two datetimes of different zones in a repeated hour never compare equal).
    values = [
        v.astimezone(datetime.UTC) if isinstance(v, datetime.datetime) and v.tzinfo else v
        for v in table.column("result").to_pylist()
    ]
    return values, built.warnings()


def evaluate(
    root: Path,
    expression: str,
    columns: Columns,
    user: UserFacts | None = None,
    source: ExtractSource | None = None,
    now: datetime.datetime | None = None,
    connection: duckdb.DuckDBPyConnection | None = None,
) -> Outcome:
    plan, kind = compile_plan(expression, columns)
    values, warnings = run_plan(
        root, source or write_table(root, columns), plan, user, connection, now
    )
    return Outcome(values, {w.code: w.rows for w in warnings}, kind)


def decimal_of(value: Any) -> decimal.Decimal:
    return decimal.Decimal(str(value))


def date_of(text: str) -> datetime.date:
    return datetime.date.fromisoformat(text)
