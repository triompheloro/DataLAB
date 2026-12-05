# SPDX-License-Identifier: AGPL-3.0-or-later
# ruff: noqa: E501
# Justification: E501 - a corpus case is a code string kept whole, so that it reads as the edit it is
"""combine.join: a join with several keys (SQL). 50 hand edits of the base code."""

from typing import Any

from .base import Builder


def key(left: str, right: str) -> dict[str, str]:
    return {"left": left, "right": right}


BASE = """SELECT l.*, r."Name", r."Tier"
FROM {orders} AS l
LEFT JOIN {customers} AS r
  ON l."CustomerId" = r."Id" AND l."Region" = r."Zone\""""

K1 = key("CustomerId", "Id")
K2 = key("Region", "Zone")
PARAMS = {"kind": "left", "keys": [K1, K2], "bring": ["Name", "Tier"]}


def build() -> list[dict[str, Any]]:
    b = Builder(
        "combine.join",
        "sql",
        {"inputs": ["orders", "customers"], "output": "enriched"},
        BASE,
        PARAMS,
    )
    b.same("format", "SELECT l.*", "select l.*", "SELECT in lower case")
    b.same("format", "LEFT JOIN", "left join", "LEFT JOIN in lower case")
    b.same("format", 'r."Zone"', 'r."Zone";', "trailing semicolon")
    b.same("comment", "\nLEFT JOIN", " -- customers\nLEFT JOIN", "line comment")
    b.same("comment", "AND l.", "/* both keys */ AND l.", "block comment between the keys")
    b.same("format", 'r."Name", r."Tier"', 'r."Name",\n       r."Tier"', "bring list on two lines")
    b.same("format", "AS l", "l", "alias without AS (left)")
    b.same("format", "AS r", "r", "alias without AS (right)")
    b.full(
        "alias",
        'SELECT o.*, c."Name", c."Tier"\nFROM {orders} AS o\nLEFT JOIN {customers} AS c\n  ON o."CustomerId" = c."Id" AND o."Region" = c."Zone"',
        "match",
        PARAMS,
        "aliases o and c",
    )
    b.full(
        "alias",
        'SELECT r.*, l."Name", l."Tier"\nFROM {orders} AS r\nLEFT JOIN {customers} AS l\n  ON r."CustomerId" = l."Id" AND r."Region" = l."Zone"',
        "match",
        PARAMS,
        "aliases l and r swapped: roles come from position, not name",
    )
    b.chg("kind", "LEFT JOIN", "INNER JOIN", {"kind": "inner"}, "INNER JOIN")
    b.chg("kind", "LEFT JOIN", "JOIN", {"kind": "inner"}, "bare JOIN is inner")
    b.same("kind", "LEFT JOIN", "LEFT OUTER JOIN", "LEFT OUTER JOIN")
    b.chg("kind", "LEFT JOIN", "RIGHT JOIN", {"kind": "right"}, "RIGHT JOIN")
    b.chg("kind", "LEFT JOIN", "FULL OUTER JOIN", {"kind": "full"}, "FULL OUTER JOIN")
    b.rej("kind", "LEFT JOIN", "LEFT SEMI JOIN", "a semi join: no right columns exist")
    b.rej("kind", "LEFT JOIN", "NATURAL LEFT JOIN", "NATURAL JOIN with an ON clause is invalid")
    b.same(
        "keys",
        'l."CustomerId" = r."Id"',
        'r."Id" = l."CustomerId"',
        "one equality written right = left",
    )
    b.same(
        "keys",
        'l."CustomerId" = r."Id" AND l."Region" = r."Zone"',
        'r."Id" = l."CustomerId" AND r."Zone" = l."Region"',
        "both equalities flipped",
    )
    b.chg(
        "keys",
        'l."CustomerId" = r."Id" AND l."Region" = r."Zone"',
        'l."Region" = r."Zone" AND l."CustomerId" = r."Id"',
        {"keys": [K2, K1]},
        "keys in the other order",
    )
    b.chg(
        "keys",
        'r."Id"',
        'r."CustomerCode"',
        {"keys.0.right": "CustomerCode"},
        "another right column",
    )
    b.chg("keys", 'l."CustomerId"', 'l."Buyer"', {"keys.0.left": "Buyer"}, "another left column")
    b.chg(
        "keys",
        'AND l."Region" = r."Zone"',
        'AND l."Region" = r."Zone" AND l."Year" = r."Year"',
        {"keys": [K1, K2, key("Year", "Year")]},
        "a third key",
    )
    b.chg("keys", ' AND l."Region" = r."Zone"', "", {"keys": [K1]}, "one key only")
    b.full(
        "keys",
        BASE.replace('ON l."CustomerId" = r."Id" AND l."Region" = r."Zone"', 'USING ("Id")'),
        "either",
        {"kind": "left", "keys": [key("Id", "Id")], "bring": ["Name", "Tier"]},
        "USING",
    )
    b.rej(
        "keys",
        'l."Region" = r."Zone"',
        'l."Region" = l."Zone"',
        "a key comparing the left side with itself",
    )
    b.rej(
        "keys",
        'l."Region" = r."Zone"',
        'r."Region" = r."Zone"',
        "a key comparing the right side with itself",
    )
    b.rej("keys", 'l."Region" = r."Zone"', "l.\"Region\" = 'N'", "a key against a constant")
    b.rej("keys", 'l."Region" = r."Zone"', 'l."Region" <> r."Zone"', "an inequality")
    b.rej("keys", 'l."Region" = r."Zone"', 'l."Region" < r."Zone"', "a range comparison")
    b.rej("keys", 'l."Region" = r."Zone"', 'l."Region" = UPPER(r."Zone")', "a function on a key")
    b.rej("keys", 'AND l."Region" = r."Zone"', 'OR l."Region" = r."Zone"', "OR between keys")
    b.rej(
        "keys",
        'AND l."Region" = r."Zone"',
        'AND l."Region" = r."Zone" AND l."Amount" > 0',
        "an extra filter in ON",
    )
    b.rej(
        "keys",
        'l."CustomerId" = r."Id" AND l."Region" = r."Zone"',
        '"CustomerId" = "Id" AND "Region" = "Zone"',
        "unqualified keys",
    )
    b.chg("bring", 'r."Name", r."Tier"', 'r."Name"', {"bring": ["Name"]}, "one column fewer")
    b.chg(
        "bring",
        'r."Name", r."Tier"',
        'r."Tier", r."Name"',
        {"bring": ["Tier", "Name"]},
        "bring order changed",
    )
    b.chg(
        "bring",
        'r."Name", r."Tier"',
        'r."Name", r."Tier", r."Phone"',
        {"bring": ["Name", "Tier", "Phone"]},
        "one column more",
    )
    b.rej("bring", 'r."Name", r."Tier"', "r.*", "all right columns")
    b.rej("bring", 'r."Name", r."Tier"', 'l."Amount", r."Name"', "a left column listed again")
    b.rej("bring", 'r."Name", r."Tier"', 'r."Name", r."Tier" AS "Level"', "a renamed bring column")
    b.rej("bring", 'r."Name", r."Tier"', 'r."Name", UPPER(r."Tier")', "an expression in the list")
    b.rej("bring", 'SELECT l.*, r."Name", r."Tier"', "SELECT *", "SELECT *")
    b.rej("bring", "SELECT l.*,", 'SELECT r."Name", l.*,', "a right column before the left ones")
    b.rej("input", "{customers}", "{products}", "another right input")
    b.full(
        "input",
        'SELECT l.*, r."Name", r."Tier"\nFROM {customers} AS l\nLEFT JOIN {orders} AS r\n  ON l."CustomerId" = r."Id" AND l."Region" = r."Zone"',
        "reject",
        None,
        "left and right inputs exchanged",
    )
    b.rej("structure", 'r."Zone"', 'r."Zone"\nWHERE l."Amount" > 0', "WHERE added")
    b.rej("structure", 'r."Zone"', 'r."Zone"\nORDER BY l."Amount"', "ORDER BY added")
    b.rej("structure", "SELECT l.*", "SELECT DISTINCT l.*", "DISTINCT")
    b.rej(
        "structure",
        'r."Zone"',
        'r."Zone"\nJOIN {regions} AS g ON g."Code" = l."Region"',
        "a third input",
    )
    b.rej(
        "structure",
        "LEFT JOIN {customers} AS r",
        "LEFT JOIN (SELECT * FROM {customers}) AS r",
        "a subquery as the right side",
    )
    return b.finish()
