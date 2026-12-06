# SPDX-License-Identifier: AGPL-3.0-or-later
"""A small deterministic database for the equivalence and mutation tests: three tables whose
columns are the names the fixture parameters draw from, all integers from 0 to 9 (and some nulls),
so that any parameters the kit generates can run.

The tables exist twice: as in-memory tables, which the SQL text of a step runs against, and as
Parquet files, which a plan node scans. Both are on one locked-down connection that reads nothing
but its own folder and reaches nothing else, because a mutated code is arbitrary text."""

import uuid
from pathlib import Path
from typing import Any, Final

import duckdb
import pyarrow as pa  # type: ignore[import-untyped]  # pyarrow ships no type stubs
from datalab_common.layout import extract_part

from datalab_query.codegen.context import Context
from datalab_query.codegen.kit.params import NAMES
from datalab_query.guard.connection import locked_connection
from datalab_query.guard.text import scan
from datalab_query.planner.plan import ExtractSource, PlanNode, Scan, parse_plan
from datalab_query.sqlgen.relation import build

TABLES: Final = {"input": 150, "orders": 90, "customers": 40}
Answer = tuple[list[str], list[tuple[Any, ...]]]


def _table(count: int) -> Any:
    rows = [
        [None if (r * 3 + i * 7) % 13 == 0 else (r * 5 + i * 11) % 10 for i in range(len(NAMES))]
        for r in range(count)
    ]
    return pa.table(
        {
            name: pa.array(column, pa.int64())
            for name, column in zip(NAMES, zip(*rows, strict=True), strict=True)
        }
    )


def _quoted(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


class Tables:
    """The tables, their Parquet files under `root`, and the connection that runs on them."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.sources: dict[str, ExtractSource] = {}
        for table, count in TABLES.items():
            dataset = uuid.uuid5(uuid.NAMESPACE_URL, f"codegen-kit/{table}")
            key = extract_part(dataset, 1, 0)
            (root / key).parent.mkdir(parents=True, exist_ok=True)
            with duckdb.connect(":memory:") as writer:
                writer.from_arrow(_table(count)).write_parquet(str(root / key))
            self.sources[table] = ExtractSource(dataset_id=dataset, version=1, files=(key,))
        self.engine = locked_connection(root, spill_path=root / "spill")
        for table, source in self.sources.items():
            self.engine.read_parquet([str(root / name) for name in source.files]).create(table)

    def scan(self, table: str = "input") -> Scan:
        return Scan(source=self.sources[table])

    def sql(self, code: str, context: Context) -> Answer | tuple[str, str]:
        """The columns and the rows (in a fixed order) of a step's SQL over the tables, each
        `{name}` naming the table of that name; `("error", name)` when the engine refuses it."""
        text = scan(code, {name: _quoted(name) for name in context.references})
        try:
            relation = self.engine.sql(text)
            if relation is None:
                return "error", "NoRelation"
            return list(relation.columns), sorted(relation.fetchall(), key=repr)
        except duckdb.Error as error:
            return "error", type(error).__name__

    def plan(self, node: PlanNode) -> Answer:
        relation = build(self.engine, parse_plan(node.model_dump_json()), self.root)
        return list(relation.columns), sorted(relation.fetchall(), key=repr)
