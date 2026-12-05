# SPDX-License-Identifier: AGPL-3.0-or-later
"""A small deterministic DuckDB database, to check that the SQL labels of the corpus mean what
they say: an edit labelled `match` must return the same rows as the code generated from its
expected parameters."""

import re
from typing import Any

import duckdb

TEXT = [
    "Status",
    "Region",
    "Customer",
    "Channel",
    "Tier",
    "State",
    "Country",
    "Name",
    "Phone",
    "Zone",
    "Code",
]
NUM = [
    "Amount", "Year", "Month", "Cost", "Revenue", "Vip", "Score", "Fiscal", "Id",
    "CustomerId", "Buyer", "CustomerCode",
]  # fmt: skip
WORDS = ["paid", "open", "refunded", "N", "S", "E", "W", "web", "shop", "a", "b", "x", "y", "z"]


def value(column: str, row: int, offset: int) -> Any:
    k = row * 7 + offset * 13
    if k % 11 == 0:
        return None
    if column in NUM:
        return {"Year": 2022 + k % 4, "Month": 1 + k % 12, "Vip": k % 2, "Score": k % 7}.get(
            column, (k * 37) % 300
        )
    return WORDS[(k * 5 + offset) % len(WORDS)]


def build_connection() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect(":memory:")
    con.execute("SET threads TO 1")
    columns = [(c, "VARCHAR") for c in TEXT] + [(c, "BIGINT") for c in NUM]
    ddl = ", ".join(f'"{c}" {t}' for c, t in columns)
    for table, rows in (("input", 240), ("orders", 120), ("customers", 40)):
        con.execute(f"CREATE TABLE {table} ({ddl})")
        for r in range(rows):
            vals = [value(c, r, i) for i, (c, _) in enumerate(columns)]
            if table == "customers":
                vals[[c for c, _ in columns].index("Id")] = r % 12
                vals[[c for c, _ in columns].index("Zone")] = WORDS[r % 7]
            if table == "orders":
                vals[[c for c, _ in columns].index("CustomerId")] = r % 14
            marks = ", ".join("?" for _ in vals)
            con.execute(f"INSERT INTO {table} VALUES ({marks})", vals)  # noqa: S608 - fixed table names
    return con


def rows_of(con: duckdb.DuckDBPyConnection, sql: str) -> tuple[list[str], list[tuple[Any, ...]]]:
    """Run a step's SQL, naming its placeholders after the fixture tables."""
    text = re.sub(r"\{(\w+)\}", lambda m: m.group(1), sql)
    cursor = con.execute(text)
    names = [d[0] for d in cursor.description]
    return names, sorted(cursor.fetchall(), key=repr)
