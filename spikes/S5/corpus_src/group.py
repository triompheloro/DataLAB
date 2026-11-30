# SPDX-License-Identifier: AGPL-3.0-or-later
# ruff: noqa: E501
# Justification: E501 - a corpus case is a code string kept whole, so that it reads as the edit it is
"""reshape.group: group and aggregate (SQL). 50 hand edits of the base code."""

from typing import Any

from .base import Builder


def ag(column: str | None, func: str, alias: str) -> dict[str, Any]:
    return {"column": column, "func": func, "as": alias}


BASE = """SELECT "Region", "Year", SUM("Amount") AS "Total", COUNT(*) AS "Orders"
FROM {input}
GROUP BY "Region", "Year\""""

PARAMS = {
    "by": ["Region", "Year"],
    "aggs": [ag("Amount", "sum", "Total"), ag(None, "count", "Orders")],
}


def build() -> list[dict[str, Any]]:
    b = Builder("reshape.group", "sql", {"inputs": ["input"], "output": "totals"}, BASE, PARAMS)
    b.same("format", "SELECT", "select", "SELECT in lower case")
    b.same("format", "GROUP BY", "group by", "GROUP BY in lower case")
    b.same("format", "SUM(", "sum(", "function name in lower case")
    b.same(
        "format",
        'SELECT "Region", "Year", SUM("Amount") AS "Total", COUNT(*) AS "Orders"',
        'SELECT "Region",\n       "Year",\n       SUM("Amount") AS "Total",\n       COUNT(*) AS "Orders"',
        "one item per line",
    )
    b.same(
        "format", 'GROUP BY "Region", "Year"', 'GROUP BY "Region", "Year";', "trailing semicolon"
    )
    b.same("comment", "\nFROM", " -- by region\nFROM", "line comment")
    b.same("comment", "SUM(", "/* money */ SUM(", "block comment in the list")
    b.same("format", 'SUM("Amount") AS "Total"', 'SUM("Amount") "Total"', "alias without AS")
    b.full(
        "alias",
        'SELECT t."Region", t."Year", SUM(t."Amount") AS "Total", COUNT(*) AS "Orders"\nFROM {input} AS t\nGROUP BY t."Region", t."Year"',
        "match",
        PARAMS,
        "table alias qualifying every column",
    )
    b.same(
        "order",
        'GROUP BY "Region", "Year"',
        'GROUP BY "Year", "Region"',
        "GROUP BY keys in another order, SELECT unchanged",
    )
    b.either("equivalent", 'GROUP BY "Region", "Year"', "GROUP BY 1, 2", {}, "GROUP BY ordinals")
    b.either("equivalent", 'GROUP BY "Region", "Year"', "GROUP BY ALL", {}, "GROUP BY ALL")
    b.chg(
        "order",
        'SUM("Amount") AS "Total", COUNT(*) AS "Orders"',
        'COUNT(*) AS "Orders", SUM("Amount") AS "Total"',
        {"aggs": [ag(None, "count", "Orders"), ag("Amount", "sum", "Total")]},
        "aggregates swapped",
    )
    b.rej(
        "order",
        '"Region", "Year", SUM("Amount") AS "Total", COUNT(*) AS "Orders"',
        'SUM("Amount") AS "Total", "Region", "Year", COUNT(*) AS "Orders"',
        "a key after an aggregate: column order differs from the step's output",
    )
    b.chg(
        "order",
        '"Region", "Year",',
        '"Year", "Region",',
        {"by": ["Year", "Region"]},
        "SELECT keys swapped, GROUP BY not: the output order is the SELECT order",
    )
    b.chg("function", 'SUM("Amount")', 'AVG("Amount")', {"aggs.0.func": "avg"}, "SUM to AVG")
    b.chg("function", 'SUM("Amount")', 'MIN("Amount")', {"aggs.0.func": "min"}, "SUM to MIN")
    b.chg("function", 'SUM("Amount")', 'MAX("Amount")', {"aggs.0.func": "max"}, "SUM to MAX")
    b.chg(
        "function",
        "COUNT(*)",
        'COUNT("Amount")',
        {"aggs.1.column": "Amount"},
        "COUNT(*) to COUNT of a column",
    )
    b.chg(
        "function",
        'SUM("Amount")',
        'COUNT(DISTINCT "Customer")',
        {"aggs.0": ag("Customer", "count_distinct", "Total")},
        "count of distinct values",
    )
    b.either("equivalent", "COUNT(*)", "COUNT(1)", {}, "COUNT(1)")
    b.chg(
        "column", 'SUM("Amount")', 'SUM("Revenue")', {"aggs.0.column": "Revenue"}, "another column"
    )
    b.chg("alias", 'AS "Total"', 'AS "Revenue"', {"aggs.0.as": "Revenue"}, "another alias")
    b.chg(
        "alias",
        'AS "Orders"',
        'AS "Say ""hi"""',
        {"aggs.1.as": 'Say "hi"'},
        "an alias with a quote",
    )
    b.full(
        "keys",
        'SELECT "Region", "Year", "Month", SUM("Amount") AS "Total", COUNT(*) AS "Orders"\nFROM {input}\nGROUP BY "Region", "Year", "Month"',
        "match",
        {"by": ["Region", "Year", "Month"], "aggs": PARAMS["aggs"]},
        "a key added in SELECT and GROUP BY",
    )
    b.full(
        "keys",
        'SELECT "Region", SUM("Amount") AS "Total", COUNT(*) AS "Orders"\nFROM {input}\nGROUP BY "Region"',
        "match",
        {"by": ["Region"], "aggs": PARAMS["aggs"]},
        "a key removed in SELECT and GROUP BY",
    )
    b.full(
        "keys",
        'SELECT "Country", "Year", SUM("Amount") AS "Total", COUNT(*) AS "Orders"\nFROM {input}\nGROUP BY "Country", "Year"',
        "match",
        {"by": ["Country", "Year"], "aggs": PARAMS["aggs"]},
        "a key replaced",
    )
    b.rej(
        "keys",
        'GROUP BY "Region", "Year"',
        'GROUP BY "Region", "Year", "Month"',
        "GROUP BY has a key SELECT does not show",
    )
    b.rej(
        "keys",
        'GROUP BY "Region", "Year"',
        'GROUP BY "Region"',
        "SELECT shows a key GROUP BY does not group by",
    )
    b.rej(
        "keys",
        'GROUP BY "Region", "Year"',
        'GROUP BY "Region", "Country"',
        "GROUP BY on another column than SELECT",
    )
    b.chg(
        "aggs",
        'COUNT(*) AS "Orders"',
        'COUNT(*) AS "Orders", MAX("Amount") AS "Biggest"',
        {"aggs": [*PARAMS["aggs"], ag("Amount", "max", "Biggest")]},
        "an aggregate added",
    )
    b.chg(
        "aggs",
        'SUM("Amount") AS "Total", COUNT(*) AS "Orders"',
        'COUNT(*) AS "Orders"',
        {"aggs": [ag(None, "count", "Orders")]},
        "an aggregate removed",
    )
    b.rej(
        "aggs",
        'COUNT(*) AS "Orders"',
        'COUNT(*) AS "Orders", SUM("Amount") AS "Total"',
        "two aggregates with one alias",
    )
    b.rej(
        "aggs",
        'SUM("Amount") AS "Total"',
        'SUM("Amount") AS "Region"',
        "an alias that collides with a key",
    )
    b.rej("aggs", 'COUNT(*) AS "Orders"', "COUNT(*)", "an aggregate without an alias")
    b.rej("expression", 'SUM("Amount")', 'SUM("Amount" * 2)', "an expression inside the aggregate")
    b.rej(
        "expression",
        'SUM("Amount") AS "Total"',
        'ROUND(SUM("Amount"), 2) AS "Total"',
        "a function around the aggregate",
    )
    b.rej("expression", 'SUM("Amount")', 'SUM(DISTINCT "Amount")', "SUM DISTINCT")
    b.rej(
        "expression", 'SUM("Amount")', 'MEDIAN("Amount")', "a function the step type does not have"
    )
    b.rej(
        "expression",
        'COUNT(*) AS "Orders"',
        'COUNT(*) FILTER (WHERE "Amount" > 0) AS "Orders"',
        "FILTER clause",
    )
    b.rej("expression", 'COUNT(*) AS "Orders"', 'COUNT(*) OVER () AS "Orders"', "a window function")
    b.rej(
        "expression", '"Region", "Year", SUM', 'UPPER("Region"), "Year", SUM', "a function on a key"
    )
    b.rej(
        "structure",
        'GROUP BY "Region", "Year"',
        'WHERE "Amount" > 0\nGROUP BY "Region", "Year"',
        "WHERE added",
    )
    b.rej(
        "structure",
        'GROUP BY "Region", "Year"',
        'GROUP BY "Region", "Year"\nHAVING COUNT(*) > 1',
        "HAVING added",
    )
    b.rej(
        "structure",
        'GROUP BY "Region", "Year"',
        'GROUP BY "Region", "Year"\nORDER BY "Total" DESC',
        "ORDER BY added",
    )
    b.rej(
        "structure",
        'GROUP BY "Region", "Year"',
        'GROUP BY "Region", "Year"\nLIMIT 5',
        "LIMIT added",
    )
    b.rej("structure", "SELECT", "SELECT DISTINCT", "DISTINCT")
    b.rej("input", "FROM {input}", "FROM {customers}", "another input")
    b.rej("input", "FROM {input}", 'FROM {input} JOIN {customers} USING ("Id")', "a join")
    b.rej(
        "structure",
        'SELECT "Region", "Year", SUM("Amount") AS "Total", COUNT(*) AS "Orders"',
        "SELECT *",
        "SELECT *",
    )
    return b.finish()
