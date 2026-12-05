# SPDX-License-Identifier: AGPL-3.0-or-later
# ruff: noqa: E501
# Justification: E501 - prose reasons and SQL snippets stay on one line, so that a case reads as one statement
"""Reference cases with a row-level security scenario (AC3): each runs under the rules of
`rls.py`; the expected result is the oracle on the model restricted by the same rule in Python."""

from casebase import Case, ctx, ds_cols
from cases_agg import QTY, REGION, YEAR, eq
from oracle import div, rev

CASES: list[Case] = []
COUNTRY = "Customers.Country"


def s(cid: str, scenario: str, expr: str, why: str, f, gb: tuple = (), gap: str = "") -> None:  # type: ignore[no-untyped-def, type-arg]
    CASES.append(
        Case(cid, "measure", expr, why, group_by=list(gb), oracle=f, rls=scenario, gap=gap)
    )


s(
    "S-001",
    "west_only",
    "[Total revenue]",
    "The rule hides every other region: the total is West's.",
    lambda g: rev(g.rows),
    (),
)
s(
    "S-002",
    "west_only",
    "CALCULATE([Total revenue], ALL())",
    "ALL() acts on the query's filters, not on security: still West only.",
    lambda g: rev(ctx(g, drop="*")),
    (REGION,),
)
s(
    "S-003",
    "west_only",
    "CALCULATE([Total revenue], REMOVEFILTERS(Sales))",
    "REMOVEFILTERS(dataset) cannot widen the rows; the year grouping, on another dataset, stays.",
    lambda g: rev(ctx(g, drop=ds_cols("Sales"))),
    (YEAR,),
)
s(
    "S-004",
    "west_only",
    'CALCULATE([Total revenue], Sales[Region] = "East")',
    "A modifier cannot select hidden rows: empty.",
    lambda g: rev(ctx(g, drop={REGION}, add=(eq(REGION, "East"),))),
    (),
)
s(
    "S-005",
    "west_only",
    "[Share of total]",
    "The denominator ALL() is West only too, so the share is 1.",
    lambda g: div(rev(g.rows), rev(ctx(g, drop="*"))),
    (YEAR,),
)
s(
    "S-006",
    "fr_customers",
    "[Total revenue]",
    "A rule on Customers filters the sales of the query, grouped by year.",
    lambda g: rev(g.rows),
    (YEAR,),
)
s(
    "S-007",
    "fr_customers",
    "COUNTROWS(Sales)",
    "The query names no Customers column, the rule still applies; the order without customer is excluded (inner semantics).",
    lambda g: len(g.rows),
    (),
    gap="G16",
)
s(
    "S-008",
    "year_2024",
    "CALCULATE([Total revenue], SAMEPERIODLASTYEAR())",
    "The date table only has 2024: the previous year does not exist for this user.",
    lambda g: None,
    (YEAR,),
)
s(
    "S-009",
    "year_2024",
    "CALCULATE([Total revenue], DATESBETWEEN(DATE(2023, 1, 1), DATE(2024, 12, 31)))",
    "A date range cannot reach 2023.",
    lambda g: rev(g.all),
    (),
)
s(
    "S-010",
    "fr_customers",
    "CALCULATE([Total revenue], ALL())",
    "ALL() with a rule on a dimension, grouped by country: only FR.",
    lambda g: rev(ctx(g, drop="*")),
    (COUNTRY,),
)
s(
    "S-011",
    "fr_customers",
    "COUNTROWS(Customers)",
    "The dimension's own scan is secured: 3 French customers.",
    lambda g: len(g.model.customers),
    (),
)
s(
    "S-012",
    "two_rules",
    "[Total revenue]",
    "Two applicable rules are a union: West and East.",
    lambda g: rev(g.rows),
    (REGION,),
)
s(
    "S-013",
    "no_rule_matches",
    "[Total revenue]",
    "No applicable rule: empty relation, the grand total is empty.",
    lambda g: None,
    (),
)
s(
    "S-014",
    "missing_attribute",
    "COUNTROWS(Sales)",
    "A missing user attribute grants nothing; naive empty = empty would expose the orders with empty status.",
    lambda g: 0,
    (),
    gap="G15",
)
s(
    "S-015",
    "hardware",
    "SUM(Sales[Quantity] * Products[UnitCost])",
    "A rule on Products restricts the sales that reach it.",
    lambda g: sum(r[QTY] * r["Products.UnitCost"] for r in g.rows),
    (REGION,),
)
s(
    "S-016",
    "west_only",
    "DISTINCTCOUNT(Sales[CustomerId])",
    "Distinct customers among West's orders.",
    lambda g: len({r["Sales.CustomerId"] for r in g.rows if r["Sales.CustomerId"] is not None}),
    (),
)
