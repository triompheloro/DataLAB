# SPDX-License-Identifier: AGPL-3.0-or-later
# ruff: noqa: E501, S608
# Justification: E501 - the SQL strings stay on one line; S608 - the hand-written baseline SQL is
# fixed text with no input, and the spike's own generated SQL is measured as is (spike S3, WP-S3).
"""Acceptance criterion 5: the cost of the generated queries, for ten representative measures.

For each measure: the size of the generated SQL, the number of CTEs, joins and scans of the fact
table, the DuckDB plan size, and the median run time of the generated query against a baseline
written by hand for the same result. On the sample model and, as an indication only, on the sample
model repeated to one million sales rows in memory (the dataset of WP-S1 was not available)."""

import json
import re
import statistics
import sys
import time
from pathlib import Path

import duckdb
from compiler import Security, compile_query
from engine import connect

TEN = [
    ("revenue by year", ["Calendar.Year"], [], "[Total revenue]"),
    ("average basket by region", ["Sales.Region"], [], "[Average basket]"),
    ("margin pct by category", ["Products.Category"], [], "[Margin pct]"),
    ("share of total by region", ["Sales.Region"], [], "[Share of total]"),
    (
        "share within year by quarter",
        ["Calendar.Year", "Calendar.Quarter"],
        [],
        "DIVIDE([Total revenue], CALCULATE([Total revenue], ALLEXCEPT(Calendar, Calendar[Year])))",
    ),
    ("revenue last year by month", ["Calendar.Year", "Calendar.Month"], [], "[Revenue last year]"),
    ("growth by month", ["Calendar.Year", "Calendar.Month"], [], "[Growth]"),
    ("revenue ytd by month", ["Calendar.Year", "Calendar.Month"], [], "[Revenue YTD]"),
    (
        "previous period by month",
        ["Calendar.Year", "Calendar.Month"],
        [],
        "CALCULATE([Total revenue], PREVIOUSPERIOD())",
    ),
    (
        "west share of orders by year",
        ["Calendar.Year"],
        [],
        'DIVIDE(CALCULATE([Order count], Sales[Region] = "West"), CALCULATE([Order count], ALL()))',
    ),
]

FROM = 'FROM raw_Sales s LEFT JOIN raw_Calendar c ON s.OrderDate = c."Date"'
HAND = {
    "revenue by year": f'SELECT c."Year", SUM(s.Amount) {FROM} GROUP BY 1',
    "average basket by region": "SELECT Region, SUM(Amount) / COUNT(*) FROM raw_Sales GROUP BY 1",
    "margin pct by category": (
        "SELECT p.Category, (SUM(s.Amount) - SUM(s.Quantity * p.UnitCost)) / SUM(s.Amount) "
        "FROM raw_Sales s LEFT JOIN raw_Products p ON s.ProductId = p.Id GROUP BY 1"
    ),
    "share of total by region": "SELECT Region, SUM(Amount) / SUM(SUM(Amount)) OVER () FROM raw_Sales GROUP BY 1",
    "share within year by quarter": (
        f'SELECT c."Year", c.Quarter, SUM(s.Amount) / SUM(SUM(s.Amount)) OVER (PARTITION BY c."Year") {FROM} GROUP BY 1, 2'
    ),
    "revenue last year by month": (
        f'WITH m AS (SELECT c."Year" y, c."Month" mo, SUM(s.Amount) a {FROM} GROUP BY 1, 2) '
        "SELECT cur.y, cur.mo, prev.a FROM m cur LEFT JOIN m prev ON prev.y = cur.y - 1 AND prev.mo = cur.mo"
    ),
    "growth by month": (
        f'WITH m AS (SELECT c."Year" y, c."Month" mo, SUM(s.Amount) a {FROM} GROUP BY 1, 2) '
        "SELECT cur.y, cur.mo, (cur.a - COALESCE(prev.a, 0)) / NULLIF(prev.a, 0) FROM m cur LEFT JOIN m prev ON prev.y = cur.y - 1 AND prev.mo = cur.mo"
    ),
    "revenue ytd by month": (
        f'WITH m AS (SELECT c."Year" y, c."Month" mo, SUM(s.Amount) a {FROM} GROUP BY 1, 2) '
        "SELECT y, mo, SUM(a) OVER (PARTITION BY y ORDER BY mo) FROM m"
    ),
    "previous period by month": (
        f'WITH m AS (SELECT c."Year" y, c."Month" mo, SUM(s.Amount) a {FROM} GROUP BY 1, 2) '
        "SELECT y, mo, (SELECT SUM(a) FROM m p WHERE p.y * 12 + p.mo = cur.y * 12 + cur.mo - 1) FROM m cur"
    ),
    "west share of orders by year": (
        f'SELECT c."Year", COUNT(*) FILTER (WHERE s.Region = \'West\') / (SELECT COUNT(*) FROM raw_Sales) {FROM} GROUP BY 1'
    ),
}  # fmt: skip


def stats(sql: str) -> dict[str, int]:
    ctes = len(re.findall(r"^\w+ AS \(|^WITH \w+ AS \(", sql, flags=re.M))
    return {
        "sql_characters": len(sql),
        "ctes": ctes,
        "joins": len(re.findall(r"\bJOIN\b", sql)),
        "fact_scans": len(re.findall(r"FROM s_Sales|JOIN s_Sales", sql)),
    }


def timed(con: duckdb.DuckDBPyConnection, sql: str, repeat: int) -> float:
    con.execute(sql).fetchall()  # warm up
    times = []
    for _ in range(repeat):
        start = time.perf_counter()
        con.execute(sql).fetchall()
        times.append((time.perf_counter() - start) * 1000)
    return statistics.median(times)


def plan_size(con: duckdb.DuckDBPyConnection, sql: str) -> int:
    text = con.execute("EXPLAIN " + sql).fetchall()[0][1]
    return len(re.findall(r"╭─ ", text))


def blow_up(con: duckdb.DuckDBPyConnection, copies: int) -> None:
    """Repeat the sales `copies` times in memory, shifting ids; same dates and dimensions."""
    con.execute(
        f"CREATE OR REPLACE TABLE raw_Sales AS SELECT * REPLACE (OrderId + 1200 * k AS OrderId) "
        f"FROM raw_Sales, range({copies}) t(k) ORDER BY OrderId"
    )


def check_same(con: duckdb.DuckDBPyConnection, name: str, generated: str, hand: str) -> None:
    """The two queries must return the same rows before either is timed."""

    def rows(sql: str) -> list[tuple[object, ...]]:
        return sorted(
            con.execute(sql).fetchall(), key=lambda r: [(v is None, str(v)) for v in r[:-1]]
        )

    got, want = rows(generated), rows(hand)
    same = len(got) == len(want) and all(
        a[:-1] == b[:-1]
        and (
            a[-1] == b[-1]
            or (
                a[-1] is not None
                and b[-1] is not None
                and abs(a[-1] - b[-1]) <= 1e-9 * max(1, abs(b[-1]))
            )
        )
        for a, b in zip(got, want, strict=True)
    )
    if not same:
        raise SystemExit(
            f"{name}: the generated and hand-written queries differ:\n{got[:3]}\n{want[:3]}"
        )


def measure(label: str, con: duckdb.DuckDBPyConnection, repeat: int) -> list[dict[str, object]]:
    rows = []
    for name, gb, filters, expr in TEN:
        sql = compile_query(Security(), gb, filters, expr)
        hand = HAND[name]
        check_same(con, name, sql, hand)
        row = {
            "measure": name,
            **stats(sql),
            "plan_operators": plan_size(con, sql),
            "hand_plan_operators": plan_size(con, hand),
            "generated_ms": round(timed(con, sql, repeat), 2),
            "hand_written_ms": round(timed(con, hand, repeat), 2),
        }
        row["ratio"] = round(row["generated_ms"] / max(row["hand_written_ms"], 0.01), 1)  # type: ignore[operator]
        rows.append(row)
    print(f"{label}: {len(rows)} measures", file=sys.stderr)
    return rows


def main() -> None:
    out = Path(__file__).resolve().parent / "results"
    out.mkdir(exist_ok=True)
    con = connect()
    sample = measure("sample model (1,200 sales)", con, 15)
    blow_up(con, 833)
    count = con.execute("SELECT COUNT(*) FROM raw_Sales").fetchone()[0]  # type: ignore[index]
    scaled = measure(f"sample repeated in memory ({count:,} sales)", con, 3)
    rows = [{"scale": "sample", "sales_rows": 1200, **r} for r in sample]
    rows += [{"scale": "repeated", "sales_rows": count, **r} for r in scaled]
    (out / "complexity.jsonl").write_text(
        "\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
