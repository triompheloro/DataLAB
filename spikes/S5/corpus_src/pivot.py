# SPDX-License-Identifier: AGPL-3.0-or-later
# ruff: noqa: E501
# Justification: E501 - a corpus case is a code string kept whole, so that it reads as the edit it is
"""reshape.pivot: rows to columns by conditional aggregation (SQL). 50 hand edits."""

from typing import Any

from .base import Builder

BASE = """SELECT "Region",
  SUM(CASE WHEN "Year" = 2023 THEN "Amount" END) AS "2023",
  SUM(CASE WHEN "Year" = 2024 THEN "Amount" END) AS "2024"
FROM {input}
GROUP BY "Region\""""

PARAMS = {
    "index": ["Region"],
    "column": "Year",
    "values": [2023, 2024],
    "value_column": "Amount",
    "agg": "sum",
}


def two(old: str, new: str) -> tuple[str, str]:
    return old, new


def build() -> list[dict[str, Any]]:
    b = Builder("reshape.pivot", "sql", {"inputs": ["input"], "output": "wide"}, BASE, PARAMS)
    c23 = 'SUM(CASE WHEN "Year" = 2023 THEN "Amount" END) AS "2023"'
    c24 = 'SUM(CASE WHEN "Year" = 2024 THEN "Amount" END) AS "2024"'
    b.same("format", "SELECT", "select", "SELECT in lower case")
    b.same_all("format", "CASE WHEN", "case when", "CASE WHEN in lower case")
    b.same("format", c23 + ",\n  " + c24, c23 + ", " + c24, "both columns on one line")
    b.same("format", 'GROUP BY "Region"', 'GROUP BY "Region";', "trailing semicolon")
    b.same("comment", "\nFROM", " -- one column per year\nFROM", "line comment")
    b.same(
        "comment",
        'THEN "Amount" END) AS "2023"',
        'THEN "Amount" /* money */ END) AS "2023"',
        "block comment inside a CASE",
    )
    b.same("format", 'AS "2023"', '"2023"', "alias without AS")
    b.same_all("format", 'THEN "Amount" END', 'THEN "Amount" ELSE NULL END', "explicit ELSE NULL")
    b.full(
        "alias",
        'SELECT t."Region",\n  SUM(CASE WHEN t."Year" = 2023 THEN t."Amount" END) AS "2023",\n  SUM(CASE WHEN t."Year" = 2024 THEN t."Amount" END) AS "2024"\nFROM {input} AS t\nGROUP BY t."Region"',
        "match",
        PARAMS,
        "table alias qualifying every column",
    )
    b.same(
        "format", 'WHEN "Year" = 2023', 'WHEN ("Year" = 2023)', "redundant parentheses in a WHEN"
    )
    b.either(
        "equivalent",
        'WHEN "Year" = 2023',
        'WHEN 2023 = "Year"',
        {},
        "operands of the comparison exchanged",
    )
    b.full(
        "equivalent",
        'SELECT "Region",\n  SUM("Amount") FILTER (WHERE "Year" = 2023) AS "2023",\n  SUM("Amount") FILTER (WHERE "Year" = 2024) AS "2024"\nFROM {input}\nGROUP BY "Region"',
        "either",
        PARAMS,
        "FILTER clause instead of CASE",
    )
    b.full(
        "equivalent",
        'PIVOT {input} ON "Year" IN (2023, 2024) USING SUM("Amount") GROUP BY "Region"',
        "either",
        PARAMS,
        "the PIVOT statement with listed values",
    )
    b.full(
        "structure",
        'PIVOT {input} ON "Year" USING SUM("Amount") GROUP BY "Region"',
        "reject",
        None,
        "the PIVOT statement with values taken from the data",
    )
    b.full(
        "agg",
        BASE.replace("SUM(", "AVG("),
        "match",
        {**PARAMS, "agg": "avg"},
        "AVG in both columns",
    )
    b.full(
        "agg",
        BASE.replace("SUM(", "MIN("),
        "match",
        {**PARAMS, "agg": "min"},
        "MIN in both columns",
    )
    b.full(
        "agg",
        BASE.replace("SUM(", "MAX("),
        "match",
        {**PARAMS, "agg": "max"},
        "MAX in both columns",
    )
    b.full(
        "agg",
        BASE.replace("SUM(", "COUNT("),
        "match",
        {**PARAMS, "agg": "count"},
        "COUNT in both columns",
    )
    b.rej("agg", c23, c23.replace("SUM", "AVG"), "one column aggregated differently")
    b.rej("agg", c24, c24.replace("SUM(", "MAX("), "another function in the second column")
    b.rej(
        "agg",
        c23,
        c23.replace(
            'SUM(CASE WHEN "Year" = 2023 THEN "Amount" END)',
            'COUNT(CASE WHEN "Year" = 2023 THEN 1 END)',
        ),
        "COUNT of the constant 1 in one column",
    )
    b.full(
        "values",
        BASE.replace(
            '"2024"\nFROM',
            '"2024",\n  SUM(CASE WHEN "Year" = 2025 THEN "Amount" END) AS "2025"\nFROM',
        ),
        "match",
        {**PARAMS, "values": [2023, 2024, 2025]},
        "a third column",
    )
    b.full(
        "values",
        BASE.replace(c23 + ",\n  ", ""),
        "match",
        {**PARAMS, "values": [2024]},
        "the first column removed",
    )
    b.chg(
        "values",
        c23 + ",\n  " + c24,
        c24 + ",\n  " + c23,
        {"values": [2024, 2023]},
        "columns swapped",
    )
    b.full(
        "values",
        BASE.replace("2023", "2022"),
        "match",
        {**PARAMS, "values": [2022, 2024]},
        "a value changed in WHEN and alias",
    )
    b.rej(
        "values",
        'WHEN "Year" = 2023 THEN',
        'WHEN "Year" = 2022 THEN',
        "WHEN changed but the alias not",
    )
    b.rej("values", 'AS "2023"', 'AS "y2023"', "an alias that is not the value")
    b.rej(
        "values",
        c23 + ",\n  " + c24,
        c23 + ",\n  " + c23.replace('"2023"', '"2023b"'),
        "the same value twice",
    )
    b.full(
        "values",
        'SELECT "Region",\n  SUM(CASE WHEN "Channel" = \'web\' THEN "Amount" END) AS "web",\n  SUM(CASE WHEN "Channel" = \'shop\' THEN "Amount" END) AS "shop"\nFROM {input}\nGROUP BY "Region"',
        "match",
        {**PARAMS, "column": "Channel", "values": ["web", "shop"]},
        "text values",
    )
    b.full(
        "values",
        'SELECT "Region",\n  SUM(CASE WHEN "Channel" = \'web\' THEN "Amount" END) AS "2023",\n  SUM(CASE WHEN "Channel" = \'shop\' THEN "Amount" END) AS "shop"\nFROM {input}\nGROUP BY "Region"',
        "reject",
        None,
        "text values with an alias taken from another value",
    )
    b.full(
        "values",
        'SELECT "Region",\n  SUM(CASE WHEN "Year" = 2023 THEN "Amount" END) AS "2023",\n  SUM(CASE WHEN "Year" = \'2024\' THEN "Amount" END) AS "2024"\nFROM {input}\nGROUP BY "Region"',
        "match",
        {**PARAMS, "values": [2023, "2024"]},
        "a number in one column, a text in the other (the schema allows both)",
    )
    b.full(
        "column",
        BASE.replace('"Year"', '"Fiscal"'),
        "match",
        {**PARAMS, "column": "Fiscal"},
        "another pivot column",
    )
    b.rej(
        "column",
        'WHEN "Year" = 2023',
        'WHEN "Fiscal" = 2023',
        "one column pivots on another column",
    )
    b.full(
        "value_column",
        BASE.replace('"Amount"', '"Revenue"'),
        "match",
        {**PARAMS, "value_column": "Revenue"},
        "another value column",
    )
    b.rej(
        "value_column",
        'THEN "Amount" END) AS "2024"',
        'THEN "Revenue" END) AS "2024"',
        "one column sums another value column",
    )
    b.rej(
        "value_column",
        'THEN "Amount" END) AS "2023"',
        'THEN "Amount" * 2 END) AS "2023"',
        "an expression as the value",
    )
    b.rej(
        "else",
        'THEN "Amount" END) AS "2023"',
        'THEN "Amount" ELSE 0 END) AS "2023"',
        "ELSE 0 changes the result",
    )
    b.full(
        "index",
        'SELECT "Region", "Channel",\n  SUM(CASE WHEN "Year" = 2023 THEN "Amount" END) AS "2023",\n  SUM(CASE WHEN "Year" = 2024 THEN "Amount" END) AS "2024"\nFROM {input}\nGROUP BY "Region", "Channel"',
        "match",
        {**PARAMS, "index": ["Region", "Channel"]},
        "two index columns",
    )
    b.full(
        "index",
        'SELECT "Region", "Channel",\n  SUM(CASE WHEN "Year" = 2023 THEN "Amount" END) AS "2023",\n  SUM(CASE WHEN "Year" = 2024 THEN "Amount" END) AS "2024"\nFROM {input}\nGROUP BY "Channel", "Region"',
        "match",
        {**PARAMS, "index": ["Region", "Channel"]},
        "GROUP BY in another order than the index",
    )
    b.rej(
        "index",
        'GROUP BY "Region"',
        'GROUP BY "Region", "Channel"',
        "GROUP BY has a column the list does not show",
    )
    b.rej("index", 'GROUP BY "Region"', "", "no GROUP BY")
    b.rej(
        "index",
        'SELECT "Region",',
        'SELECT "Region", "Channel",',
        "an index column not in GROUP BY",
    )
    b.rej(
        "structure", 'GROUP BY "Region"', 'GROUP BY "Region"\nHAVING COUNT(*) > 1', "HAVING added"
    )
    b.rej(
        "structure", 'GROUP BY "Region"', 'GROUP BY "Region"\nORDER BY "Region"', "ORDER BY added"
    )
    b.rej("structure", 'GROUP BY "Region"', 'WHERE "Amount" > 0\nGROUP BY "Region"', "WHERE added")
    b.rej("structure", '"2024"\nFROM', '"2024",\n  COUNT(*) AS "Rows"\nFROM', "an extra aggregate")
    b.rej("input", "FROM {input}", "FROM {customers}", "another input")
    b.same_all("format", "SUM(", "sum(", "function names in lower case")
    b.rej(
        "structure",
        'THEN "Amount" END) AS "2023"',
        'THEN "Amount" WHEN "Year" = 2022 THEN "Amount" END) AS "2023"',
        "a second WHEN branch",
    )
    b.rej(
        "agg",
        'SUM(CASE WHEN "Year" = 2023 THEN "Amount" END) AS "2023"',
        'SUM(DISTINCT CASE WHEN "Year" = 2023 THEN "Amount" END) AS "2023"',
        "DISTINCT inside the aggregate",
    )
    return b.finish()
