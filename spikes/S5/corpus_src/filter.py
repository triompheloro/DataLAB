# SPDX-License-Identifier: AGPL-3.0-or-later
# ruff: noqa: E501
# Justification: E501 - a corpus case is a code string kept whole, so that it reads as the edit it is
"""rows.filter: a filter with a compound condition (SQL). 50 hand edits of the base code."""

from typing import Any

from .base import Builder


def lf(field: str, op: str, value: Any = None) -> dict[str, Any]:
    leaf: dict[str, Any] = {"field": field, "op": op}
    if value is not None:
        leaf["value"] = value
    return leaf


BASE = """SELECT *
FROM {input}
WHERE "Status" = 'paid' AND ("Amount" >= 100 OR "Region" IN ('N', 'S'))"""

STATUS = lf("Status", "eq", "paid")
AMOUNT = lf("Amount", "ge", 100)
REGION = lf("Region", "in", ["N", "S"])
PARAMS = {"condition": {"all": [STATUS, {"any": [AMOUNT, REGION]}]}}
W = """WHERE "Status" = 'paid' AND ("Amount" >= 100 OR "Region" IN ('N', 'S'))"""


def build() -> list[dict[str, Any]]:
    b = Builder("rows.filter", "sql", {"inputs": ["input"], "output": "paid_orders"}, BASE, PARAMS)
    # Formatting, comments, case: the parameters do not change.
    b.same(
        "format",
        "SELECT *\nFROM {input}\nWHERE",
        "select *\nfrom {input}\nwhere",
        "SELECT, FROM and WHERE in lower case",
    )
    b.same("format", "\nFROM", " FROM", "everything on fewer lines")
    b.same(
        "format",
        "SELECT *\nFROM {input}\nWHERE",
        "SELECT *\n\n\n  FROM   {input}\n\n  WHERE",
        "extra blank lines and indentation",
    )
    b.same("format", "'S'))", "'S'));", "trailing semicolon")
    b.same("comment", "\nWHERE", " -- keep paid only\nWHERE", "line comment after FROM")
    b.same(
        "comment", "AND (", "/* high value or northern */ AND (", "block comment in the condition"
    )
    b.same(
        "format",
        "\"Status\" = 'paid'",
        "(\"Status\" = 'paid')",
        "redundant parentheses around a leaf",
    )
    b.full(
        "format",
        BASE.replace('WHERE "Status"', 'WHERE ("Status"') + ")",
        "match",
        PARAMS,
        "redundant outer parentheses on the whole condition",
    )
    b.either(
        "equivalent",
        "\"Status\" = 'paid'",
        "'paid' = \"Status\"",
        {},
        "literal on the left of an equality",
    )
    b.either(
        "equivalent",
        '"Amount" >= 100',
        '100 <= "Amount"',
        {},
        "comparison written the other way round",
    )
    b.either("equivalent", '"Status" =', "Status =", {}, "unquoted identifier")
    b.same("alias", "FROM {input}", "FROM {input} AS o", "table alias, columns still unqualified")
    b.full(
        "alias",
        "SELECT *\nFROM {input} AS o\nWHERE o.\"Status\" = 'paid' AND (o.\"Amount\" >= 100 OR o.\"Region\" IN ('N', 'S'))",
        "match",
        PARAMS,
        "table alias used to qualify every column",
    )
    b.full(
        "alias",
        "SELECT *\nFROM {input} orders\nWHERE orders.\"Status\" = 'paid' AND (orders.\"Amount\" >= 100 OR orders.\"Region\" IN ('N', 'S'))",
        "match",
        PARAMS,
        "alias without AS, qualified columns",
    )
    # Reordered clauses: the parameters follow the code.
    b.chg(
        "reorder",
        W,
        """WHERE ("Amount" >= 100 OR "Region" IN ('N', 'S')) AND "Status" = 'paid'""",
        {"condition": {"all": [{"any": [AMOUNT, REGION]}, STATUS]}},
        "AND operands swapped",
    )
    b.chg(
        "reorder",
        W,
        """WHERE "Status" = 'paid' AND ("Region" IN ('N', 'S') OR "Amount" >= 100)""",
        {"condition": {"all": [STATUS, {"any": [REGION, AMOUNT]}]}},
        "OR operands swapped",
    )
    b.chg(
        "reorder",
        "('N', 'S')",
        "('S', 'N')",
        {"condition.all.1.any.1.value": ["S", "N"]},
        "IN list reordered",
    )
    # Changed literals, columns, operators.
    b.chg(
        "literal", "'paid'", "'refunded'", {"condition.all.0.value": "refunded"}, "another status"
    )
    b.chg("literal", ">= 100", ">= 250", {"condition.all.1.any.0.value": 250}, "another threshold")
    b.chg(
        "literal",
        ">= 100",
        ">= 100.0",
        {"condition.all.1.any.0.value": 100.0},
        "100.0 is a float, not 100",
    )
    b.chg(
        "literal",
        "('N', 'S')",
        "('N', 'S', 'E')",
        {"condition.all.1.any.1.value": ["N", "S", "E"]},
        "a value added to the IN list",
    )
    b.chg(
        "literal", "'paid'", "'o''brien'", {"condition.all.0.value": "o'brien"}, "an escaped quote"
    )
    b.chg("literal", ">= 100", ">= -5", {"condition.all.1.any.0.value": -5}, "a negative number")
    b.chg(
        "literal",
        ">= 100",
        ">= '100'",
        {"condition.all.1.any.0.value": "100"},
        "a string where a number was",
    )
    b.chg("column", '"Status" =', '"State" =', {"condition.all.0.field": "State"}, "another column")
    b.chg("operator", '"Status" =', '"Status" <>', {"condition.all.0.op": "ne"}, "= becomes <>")
    b.chg(
        "operator",
        '"Amount" >= 100',
        '"Amount" IS NULL',
        {"condition.all.1.any.0": lf("Amount", "is_null")},
        "a leaf becomes IS NULL",
    )
    # Conditions added or removed.
    b.full(
        "add",
        BASE + """ AND "Year" = 2024""",
        "match",
        {"condition": {"all": [STATUS, {"any": [AMOUNT, REGION]}, lf("Year", "eq", 2024)]}},
        "a third AND condition",
    )
    b.full(
        "add",
        BASE.replace("""IN ('N', 'S'))""", """IN ('N', 'S') OR "Vip" = 1)"""),
        "match",
        {"condition": {"all": [STATUS, {"any": [AMOUNT, REGION, lf("Vip", "eq", 1)]}]}},
        "a third OR condition",
    )
    b.chg(
        "remove",
        W,
        """WHERE "Status" = 'paid\'""",
        {"condition": STATUS},
        "the OR group removed: a single leaf",
    )
    b.chg(
        "flatten",
        W,
        """WHERE "Status" = 'paid' OR ("Amount" >= 100 OR "Region" IN ('N', 'S'))""",
        {"condition": {"any": [STATUS, AMOUNT, REGION]}},
        "AND to OR: the nested OR is flattened",
    )
    b.chg(
        "flatten",
        W,
        """WHERE "Status" = 'paid' AND ("Year" = 2024 AND ("Amount" >= 100 OR "Region" IN ('N', 'S')))""",
        {"condition": {"all": [STATUS, lf("Year", "eq", 2024), {"any": [AMOUNT, REGION]}]}},
        "an AND nested in an AND is flattened",
    )
    b.chg(
        "nesting",
        W,
        W + """ AND ("Vip" = 1 OR ("Tier" = 'a' AND "Score" > 3))""",
        {
            "condition": {
                "all": [
                    STATUS,
                    {"any": [AMOUNT, REGION]},
                    {
                        "any": [
                            lf("Vip", "eq", 1),
                            {"all": [lf("Tier", "eq", "a"), lf("Score", "gt", 3)]},
                        ]
                    },
                ]
            }
        },
        "a deeper nested group",
    )
    # Equivalent rewrites outside the pattern.
    b.full(
        "equivalent",
        """SELECT *\nFROM {input}\nWHERE "Amount" BETWEEN 100 AND 200""",
        "either",
        {"condition": {"all": [lf("Amount", "ge", 100), lf("Amount", "le", 200)]}},
        "BETWEEN",
    )
    b.either(
        "equivalent",
        W,
        """WHERE NOT ("Status" = 'paid') AND ("Amount" >= 100 OR "Region" IN ('N', 'S'))""",
        {"condition.all.0": lf("Status", "ne", "paid")},
        "NOT of a leaf",
    )
    b.full(
        "equivalent",
        """SELECT *\nFROM {input}\nWHERE NOT ("Status" = 'paid' AND "Amount" >= 100)""",
        "either",
        {"condition": {"any": [lf("Status", "ne", "paid"), lf("Amount", "lt", 100)]}},
        "De Morgan",
    )
    # Code that is no longer this step.
    b.rej("structure", "'S'))", "'S'))\nORDER BY \"Amount\"", "ORDER BY added")
    b.rej("structure", "'S'))", "'S'))\nLIMIT 10", "LIMIT added")
    b.rej("structure", "SELECT *", 'SELECT "Status", "Amount"', "a column list instead of *")
    b.rej("structure", "SELECT *", "SELECT DISTINCT *", "DISTINCT")
    b.rej("structure", "'S'))", "'S'))\nGROUP BY 1", "GROUP BY added")
    b.rej(
        "expression",
        "\"Status\" = 'paid'",
        "UPPER(\"Status\") = 'PAID'",
        "a function on the column",
    )
    b.rej("expression", "\"Status\" = 'paid'", "\"Status\" LIKE 'pa%'", "LIKE")
    b.rej("expression", '"Amount" >= 100', '"Amount" >= "Cost"', "two columns compared")
    b.rej(
        "expression",
        "\"Region\" IN ('N', 'S')",
        '"Region" IN (SELECT "Code" FROM {input})',
        "a subquery",
    )
    b.rej("expression", "WHERE ", "WHERE 1 = 1 AND ", "a constant comparison added")
    b.rej("input", "FROM {input}", "FROM {customers}", "another input")
    b.rej("syntax", "'S'))", "'S')", "unbalanced parenthesis")
    b.rej("structure", W, "", "no WHERE")
    b.rej("structure", "'S'))", "'S')); SELECT 1", "a second statement")
    return b.finish()
