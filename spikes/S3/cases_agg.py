# SPDX-License-Identifier: AGPL-3.0-or-later
# ruff: noqa: E501
# Justification: E501 - prose reasons and SQL snippets stay on one line, so that a case reads as one statement
"""Reference cases, aggregate context: aggregations, measures referencing measures, every CALCULATE
modifier. Expected values come from `oracle.py` helpers, plain Python over the sample rows."""

import math
import statistics
from typing import Any

from casebase import Case, ctx, ds_cols
from cases_rows import excel_round
from oracle import div, rev, total

CASES: list[Case] = []
YEAR, QUARTER, MONTH = "Calendar.Year", "Calendar.Quarter", "Calendar.Month"
REGION, STATUS, AMOUNT, QTY = "Sales.Region", "Sales.Status", "Sales.Amount", "Sales.Quantity"
COUNTRY, SEGMENT, CATEGORY = "Customers.Country", "Customers.Segment", "Products.Category"


def eq(column: str, value: Any) -> Any:
    return lambda r: r[column] == value


def m(
    cid: str,
    expr: str,
    why: str,
    f: Any,
    gb: tuple = (),
    vf: tuple = (),
    gap: str = "",
    family: str = "",
) -> None:  # type: ignore[type-arg]
    CASES.append(
        Case(
            cid,
            "measure",
            expr,
            why,
            group_by=list(gb),
            filters=[v[0] for v in vf],
            vis=[(v[1], v[2]) for v in vf],
            oracle=f,
            gap=gap,
            family=family,
        )
    )


def e(cid: str, expr: str, code: str, why: str, gap: str = "", gb: tuple = ()) -> None:  # type: ignore[type-arg]
    CASES.append(Case(cid, "error", expr, why, group_by=list(gb), code=code, gap=gap))


def vals(rows: list[dict[str, Any]], column: str) -> list[Any]:
    return [r[column] for r in rows if r[column] is not None]


def percentile(values: list[float], k: float) -> Any:
    if not values:
        return None
    ordered = sorted(values)
    pos = k * (len(ordered) - 1)
    low = int(pos)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (pos - low)


# =============================================================== aggregations
m(
    "A-001",
    "SUM(Sales[Amount])",
    "The grand total is known by hand: 40 blocks of 30 orders, 3,150 each = 126,000 (make_model.py).",
    lambda g: total(g.rows),
)
m(
    "A-002",
    "SUM(Sales[Amount])",
    "Per year, groups come from the rows that exist.",
    lambda g: total(g.rows),
    (YEAR,),
)
m("A-004", "SUM(Sales[Amount])", "Per region, a fact column.", lambda g: total(g.rows), (REGION,))
m(
    "A-005",
    "SUM(Sales[Amount])",
    "Per customer country: the order without customer falls in an empty group. Whether a blank group is listed is not specified.",
    lambda g: total(g.rows),
    (COUNTRY,),
    gap="G16",
)
m(
    "A-007",
    "SUM(Sales[Amount])",
    "Per status: empty statuses form a group of their own (as in a pivot table).",
    lambda g: total(g.rows),
    (STATUS,),
    gap="G16",
)
m(
    "A-008",
    "AVERAGE(Sales[Amount])",
    "Mean of amounts.",
    lambda g: sum(vals(g.rows, AMOUNT)) / len(vals(g.rows, AMOUNT)),
    (REGION,),
)
m(
    "A-009",
    "AVERAGE(Sales[DiscountPct])",
    "Empty values are skipped by AVERAGE, as in Excel.",
    lambda g: (lambda xs: sum(xs) / len(xs) if xs else None)(vals(g.rows, "Sales.DiscountPct")),
    (REGION,),
)
m(
    "A-012",
    "COUNT(Sales[DiscountPct])",
    "COUNT counts numbers, not empties.",
    lambda g: len(vals(g.rows, "Sales.DiscountPct")),
    (YEAR,),
)
m(
    "A-013",
    "COUNTA(Sales[Status])",
    "COUNTA counts non-empty values.",
    lambda g: len(vals(g.rows, STATUS)),
    (REGION,),
)
m(
    "A-014",
    "COUNTBLANK(Sales[Status])",
    "COUNTBLANK counts empty values.",
    lambda g: sum(1 for r in g.rows if r[STATUS] is None),
    (REGION,),
)
m("A-015", "COUNTROWS(Sales)", "Rows of the group.", lambda g: len(g.rows), (REGION,))
m(
    "A-016",
    "DISTINCTCOUNT(Sales[CustomerId])",
    "Distinct customers: 7 of the 8 ever buy, the orphan order has none.",
    lambda g: len(set(vals(g.rows, "Sales.CustomerId"))),
    (YEAR,),
)
m(
    "A-017",
    "DISTINCTCOUNT(Sales[Status])",
    "Distinct statuses; whether an empty value counts as one is not specified (DAX counts it, Excel does not).",
    lambda g: len(set(vals(g.rows, STATUS))),
    (REGION,),
    gap="G9",
)
m(
    "A-018",
    "MEDIAN(Sales[Amount])",
    "Median; for an even count the mean of the two middle values.",
    lambda g: statistics.median(vals(g.rows, AMOUNT)),
    (CATEGORY,),
)
m(
    "A-019",
    "STDEV(Sales[Amount])",
    "Sample standard deviation.",
    lambda g: statistics.stdev(vals(g.rows, AMOUNT)),
    (YEAR,),
)
m(
    "A-022",
    "SUM(Sales[Quantity] * Products[UnitCost])",
    "A row expression over two datasets inside SUM: the cost of goods.",
    lambda g: sum(r[QTY] * r["Products.UnitCost"] for r in g.rows),
    (CATEGORY,),
)
m(
    "A-023",
    "SUM(Sales[Amount] * (1 - Sales[DiscountPct] / 100))",
    "Row arithmetic inside SUM with an empty discount counting as 0.",
    lambda g: sum(r[AMOUNT] * (1 - (r["Sales.DiscountPct"] or 0) / 100) for r in g.rows),
    (YEAR,),
)
m(
    "A-024",
    'SUMIFS(Sales[Amount], Sales[Region], "West", Sales[Status], "Paid")',
    "Conditional sum with two criteria.",
    lambda g: total([r for r in g.rows if r[REGION] == "West" and r[STATUS] == "Paid"]),
    (YEAR,),
)
m(
    "A-025",
    'SUMIF(Sales[Amount], ">100")',
    "Criterion with an operator.",
    lambda g: total([r for r in g.rows if r[AMOUNT] > 100]),
    (REGION,),
)
m(
    "A-026",
    'COUNTIFS(Sales[Quantity], ">=4", Sales[Region], "<>West")',
    "Two criteria, one with <>.",
    lambda g: sum(1 for r in g.rows if r[QTY] >= 4 and r[REGION] != "West"),
    (YEAR,),
)
m(
    "A-029",
    'MAXIFS(Sales[Amount], Sales[Region], "N*")',
    "Wildcard criterion: N* matches North only.",
    lambda g: (lambda xs: max(xs) if xs else None)(
        [r[AMOUNT] for r in g.rows if r[REGION] == "North"]
    ),
    (YEAR,),
)
m(
    "A-030",
    'COUNTIF(Sales[Status], "p*")',
    "Wildcard and case-insensitive: matches Paid.",
    lambda g: sum(1 for r in g.rows if r[STATUS] == "Paid"),
    (REGION,),
)
m(
    "A-032",
    "SUM(Customers[Id])",
    "A dimension aggregate is not filtered by the date group: filters flow from the one side to the many side only (FR-MODEL-008). 1+..+8 = 36.",
    lambda g: sum(c["Customers.Id"] for c in g.model.customers),
    (YEAR,),
)
m(
    "A-033",
    "COUNTROWS(Customers)",
    "Customers per country: the group list comes from the sales, so JP (no sale) is absent and the orphan order's empty country shows 0 customers.",
    lambda g: sum(1 for c in g.model.customers if c[COUNTRY] == g.key[0]),
    (COUNTRY,),
    gap="G6",
)
m(
    "A-034",
    "COUNTROWS(Customers)",
    "A filter on Sales does not reach Customers (FR-MODEL-008): still 8.",
    lambda g: len(g.model.customers),
    (),
    (('Sales[Region] = "West"', (REGION,), eq(REGION, "West")),),
)
m(
    "A-035",
    "PERCENTILE(Sales[Amount], 0.9)",
    "Inclusive percentile with linear interpolation, as Excel's PERCENTILE.",
    lambda g: percentile(vals(g.rows, AMOUNT), 0.9),
    (YEAR,),
)
m(
    "A-036",
    "WEIGHTEDAVERAGE(Sales[UnitPrice], Sales[Quantity])",
    "Average price weighted by quantity.",
    lambda g: sum(r["Sales.UnitPrice"] * r[QTY] for r in g.rows) / sum(r[QTY] for r in g.rows),
    (REGION,),
)
m(
    "A-037",
    "PRODUCT(Products[ListPrice])",
    "10*20*30*40*50*60 = (1*2*3*4*5*6) * 10^6 = 720,000,000, by hand.",
    lambda g: math.prod(p["Products.ListPrice"] for p in g.model.products),
    (),
)
m(
    "A-038",
    "SUM(Sales[Amount])",
    "Two filters on the same column intersect: West and East at once leave nothing, so no group.",
    lambda g: total(g.rows),
    (REGION,),
    (
        ('Sales[Region] = "West"', (REGION,), eq(REGION, "West")),
        ('Sales[Region] = "East"', (REGION,), eq(REGION, "East")),
    ),
)
m(
    "A-039",
    "SUM(Sales[Amount])",
    "SUM over no row: empty, not 0 (DAX gives blank; Excel gives 0).",
    lambda g: None,
    (),
    (
        ('Sales[Region] = "West"', (REGION,), eq(REGION, "West")),
        ('Sales[Region] = "East"', (REGION,), eq(REGION, "East")),
    ),
    gap="G2",
)
m(
    "A-040",
    "COUNTROWS(Sales)",
    "COUNTROWS over no row is 0.",
    lambda g: 0,
    (),
    (
        ('Sales[Region] = "West"', (REGION,), eq(REGION, "West")),
        ('Sales[Region] = "East"', (REGION,), eq(REGION, "East")),
    ),
)
m(
    "A-043",
    "SUM(Sales[Amount])",
    "A filter on Customers reaches the sales.",
    lambda g: total(g.rows),
    (CATEGORY,),
    (('Customers[Segment] = "Retail"', (SEGMENT,), eq(SEGMENT, "Retail")),),
)
m(
    "A-044",
    "SUM(Sales[Amount])",
    "Two dimension filters.",
    lambda g: total(g.rows),
    (),
    (
        ('Customers[Country] = "FR"', (COUNTRY,), eq(COUNTRY, "FR")),
        ('Products[Category] = "Hardware"', (CATEGORY,), eq(CATEGORY, "Hardware")),
    ),
)
# =============================================================== measures referencing measures
m(
    "M-001",
    "[Total revenue]",
    "A model measure alone equals its definition.",
    lambda g: total(g.rows),
    (YEAR,),
)
m("M-002", "[Order count]", "COUNTROWS measure.", lambda g: len(g.rows), (REGION,))
m(
    "M-003",
    "[Average basket]",
    "A measure of two measures through DIVIDE.",
    lambda g: total(g.rows) / len(g.rows),
    (REGION,),
)
m(
    "M-004",
    "[Margin]",
    "Revenue minus cost: measure of measures, the cost through a related dataset.",
    lambda g: total(g.rows) - sum(r[QTY] * r["Products.UnitCost"] for r in g.rows),
    (CATEGORY,),
)
m(
    "M-005",
    "[Margin pct]",
    "Three levels: Margin pct -> Margin -> Total revenue and Total cost.",
    lambda g: (
        (total(g.rows) - sum(r[QTY] * r["Products.UnitCost"] for r in g.rows)) / total(g.rows)
    ),
    (CATEGORY,),
)
m(
    "M-007",
    "[Total revenue] - [Total cost]",
    "Per country, including the empty-country group.",
    lambda g: total(g.rows) - sum(r[QTY] * r["Products.UnitCost"] for r in g.rows),
    (COUNTRY,),
    gap="G16",
)
m(
    "M-009",
    'IF([Total revenue] > 30000, "high", "low")',
    "A condition on a measure.",
    lambda g: "high" if total(g.rows) > 30000 else "low",
    (REGION,),
)
m(
    "M-010",
    "ROUND([Average basket], 1)",
    "ROUND of a measure.",
    lambda g: excel_round(total(g.rows) / len(g.rows), 1),
    (CATEGORY,),
)
m(
    "M-011",
    "[Total revenue] + COUNTROWS(Customers)",
    "A fact aggregate plus a dimension aggregate, each with its own base: revenue + 8.",
    lambda g: total(g.rows) + len(g.model.customers),
    (YEAR,),
)
m(
    "M-012",
    "[Total revenue] / 0",
    "Division by zero in a measure is empty with a warning, never an infinity.",
    lambda g: None,
    (),
)
m("M-014", "DIVIDE([Total revenue], 0, 0)", "DIVIDE with an otherwise value.", lambda g: 0, ())
m(
    "M-016",
    "[Margin pct] * 100",
    "Four levels deep.",
    lambda g: (
        100 * (total(g.rows) - sum(r[QTY] * r["Products.UnitCost"] for r in g.rows)) / total(g.rows)
    ),
    (YEAR,),
)
e("M-017", "[Loop A]", "E_CYCLE", "Cycles are rejected naming the cycle (FR-MODEL-012).")
m(
    "M-018",
    "[Total revenue] + [Revenue last year]",
    "Empty is 0 in arithmetic: the first year has no last year, and the sum is its own revenue.",
    lambda g: total(g.rows) + (total([r for r in g.all if r[YEAR] == g.key[0] - 1]) or 0),
    (YEAR,),
)

# =============================================================== CALCULATE: replace, keep, remove
west, east = eq(REGION, "West"), eq(REGION, "East")
m(
    "D-001",
    'CALCULATE([Total revenue], Sales[Region] = "West")',
    "A boolean modifier adds the filter.",
    lambda g: rev(ctx(g, add=(west,))),
    (),
)
m(
    "D-002",
    'CALCULATE([Total revenue], Sales[Region] = "West")',
    "West revenue in each year.",
    lambda g: rev(ctx(g, add=(west,))),
    (YEAR,),
)
m(
    "D-003",
    'CALCULATE([Total revenue], Sales[Region] = "West")',
    "Grouped by the very column the modifier replaces: the filter replaces the group's own filter, so every row shows West.",
    lambda g: rev(ctx(g, drop={REGION}, add=(west,))),
    (REGION,),
    gap="G1",
)
m(
    "D-004",
    'CALCULATE([Total revenue], Sales[Region] = "West")',
    "The modifier replaces a visual filter on the same column.",
    lambda g: rev(ctx(g, drop={REGION}, add=(west,))),
    (),
    (('Sales[Region] = "East"', (REGION,), east),),
)
m(
    "D-005",
    'CALCULATE([Total revenue], Sales[Region] = "West")',
    "Filters on other columns stay.",
    lambda g: rev(ctx(g, drop={REGION}, add=(west,))),
    (),
    (("Calendar[Year] = 2023", (YEAR,), eq(YEAR, 2023)),),
)
m(
    "D-006",
    'CALCULATE([Total revenue], Customers[Country] = "DE")',
    "A modifier on a dimension column filters the sales through the relationship.",
    lambda g: rev(ctx(g, add=(eq(COUNTRY, "DE"),))),
    (YEAR,),
)
m(
    "D-007",
    'CALCULATE([Total revenue], Customers[Country] = "DE")',
    "Grouped by that country: every row shows DE (replace).",
    lambda g: rev(ctx(g, drop={COUNTRY}, add=(eq(COUNTRY, "DE"),))),
    (COUNTRY,),
    gap="G1",
)
m(
    "D-008",
    "CALCULATE([Total revenue], Calendar[Year] = 2023)",
    "The year is replaced, the month group stays: revenue of 2023 for each month.",
    lambda g: rev(ctx(g, drop={YEAR}, add=(eq(YEAR, 2023),))),
    (MONTH,),
)
m(
    "D-009",
    'CALCULATE([Total revenue], Sales[Region] = "West", Sales[Status] = "Paid")',
    "Two modifiers: both filters apply.",
    lambda g: rev(ctx(g, add=(west, eq(STATUS, "Paid")))),
    (YEAR,),
)
m(
    "D-010",
    'CALCULATE([Total revenue], AND(Sales[Region] = "West", Sales[Status] = "Paid"))',
    "AND in one modifier equals two modifiers.",
    lambda g: rev(ctx(g, add=(west, eq(STATUS, "Paid")))),
    (YEAR,),
)
m(
    "D-013",
    "CALCULATE([Total revenue], Sales[Amount] > 100)",
    "Modifier on the measure's own column: the measure sums only larger amounts.",
    lambda g: rev(ctx(g, drop={AMOUNT}, add=(lambda r: r[AMOUNT] > 100,))),
    (REGION,),
)
m(
    "D-015",
    'CALCULATE([Total revenue], OR(Sales[Region] = "West", Sales[Status] = "Paid"))',
    "A predicate on two columns replaces the existing filters on both columns; here the visual filter on Status is dropped.",
    lambda g: rev(
        ctx(g, drop={REGION, STATUS}, add=(lambda r: r[REGION] == "West" or r[STATUS] == "Paid",))
    ),
    (),
    (('Sales[Status] = "Open"', (STATUS,), eq(STATUS, "Open")),),
    gap="G10",
)
m(
    "D-016",
    'CALCULATE([Total revenue], KEEPFILTERS(Sales[Region] = "West"))',
    "KEEPFILTERS intersects with the visual filter (West or East): West.",
    lambda g: rev(ctx(g, add=(west,))),
    (),
    (
        (
            'OR(Sales[Region] = "West", Sales[Region] = "East")',
            (REGION,),
            lambda r: r[REGION] in ("West", "East"),
        ),
    ),
)
m(
    "D-017",
    'CALCULATE([Total revenue], KEEPFILTERS(Sales[Region] = "West"))',
    "Intersection with East is empty.",
    lambda g: rev(ctx(g, add=(west,))),
    (),
    (('Sales[Region] = "East"', (REGION,), east),),
)
m(
    "D-018",
    'CALCULATE([Total revenue], KEEPFILTERS(Sales[Region] = "West"))',
    "KEEPFILTERS keeps the group's own filter: only the West row has a value.",
    lambda g: rev(ctx(g, add=(west,))),
    (REGION,),
)
m(
    "D-019",
    "CALCULATE([Total revenue], KEEPFILTERS(Calendar[Year] = 2024))",
    "Only the 2024 row has a value.",
    lambda g: rev(ctx(g, add=(eq(YEAR, 2024),))),
    (YEAR,),
)
m(
    "D-020",
    'CALCULATE([Total revenue], KEEPFILTERS(Sales[Region] = "West"), KEEPFILTERS(Sales[Region] = "East"))',
    "Two KEEPFILTERS on one column intersect: empty.",
    lambda g: rev(ctx(g, add=(west, east))),
    (),
)
m(
    "D-021",
    "CALCULATE([Total revenue], REMOVEFILTERS(Sales[Region]))",
    "Removing the filter and the grouping: each region row shows the grand total.",
    lambda g: rev(ctx(g, drop={REGION})),
    (REGION,),
)
m(
    "D-022",
    "CALCULATE([Total revenue], REMOVEFILTERS(Sales[Region]))",
    "A visual filter on the column is ignored.",
    lambda g: rev(ctx(g, drop={REGION})),
    (),
    (('Sales[Region] = "West"', (REGION,), west),),
)
m(
    "D-023",
    "CALCULATE([Total revenue], REMOVEFILTERS(Sales))",
    "Removing a whole dataset's filters leaves the filters on the date table.",
    lambda g: rev(ctx(g, drop=ds_cols("Sales"))),
    (),
    (
        ('Sales[Region] = "West"', (REGION,), west),
        ("Calendar[Year] = 2024", (YEAR,), eq(YEAR, 2024)),
    ),
)
m(
    "D-024",
    "CALCULATE([Total revenue], REMOVEFILTERS(Calendar))",
    "Removing the date table's filters keeps the region filter.",
    lambda g: rev(ctx(g, drop=ds_cols("Calendar"))),
    (),
    (
        ('Sales[Region] = "West"', (REGION,), west),
        ("Calendar[Year] = 2024", (YEAR,), eq(YEAR, 2024)),
    ),
)
m(
    "D-025",
    "CALCULATE([Total revenue], REMOVEFILTERS(Calendar[Year], Calendar[Month]))",
    "Two columns removed: the grand total on every row.",
    lambda g: rev(ctx(g, drop={YEAR, MONTH})),
    (YEAR, MONTH),
)
m(
    "D-026",
    "CALCULATE([Total revenue], REMOVEFILTERS(Calendar[Year]))",
    "Year removed, month kept: revenue of the month over both years.",
    lambda g: rev(ctx(g, drop={YEAR})),
    (YEAR, MONTH),
)
m(
    "D-027",
    "CALCULATE([Total revenue], REMOVEFILTERS(Customers))",
    "Removing the customer filters also brings back the order without customer.",
    lambda g: rev(ctx(g, drop=ds_cols("Customers"))),
    (COUNTRY,),
)
m(
    "D-028",
    "CALCULATE([Total revenue], ALL())",
    "ALL() is the grand total on every row.",
    lambda g: rev(ctx(g, drop="*")),
    (REGION,),
)
m(
    "D-029",
    "CALCULATE([Total revenue], ALL())",
    "ALL() ignores every visual filter.",
    lambda g: rev(ctx(g, drop="*")),
    (),
    (
        ("Calendar[Year] = 2024", (YEAR,), eq(YEAR, 2024)),
        ('Sales[Region] = "West"', (REGION,), west),
    ),
)
m(
    "D-030",
    "DIVIDE([Total revenue], CALCULATE([Total revenue], ALL()))",
    "Share of total, the example of the specification.",
    lambda g: div(rev(g.rows), rev(ctx(g, drop="*"))),
    (REGION,),
)
m(
    "D-031",
    "[Share of total]",
    "The same as a model measure, under a visual filter: numerator is filtered, denominator is not.",
    lambda g: div(rev(g.rows), rev(ctx(g, drop="*"))),
    (CATEGORY,),
    (("Calendar[Year] = 2024", (YEAR,), eq(YEAR, 2024)),),
)
m(
    "D-032",
    "CALCULATE([Total revenue], ALLEXCEPT(Calendar, Calendar[Year]))",
    "Every filter of the date table except the year: the year's revenue on each month row.",
    lambda g: rev(ctx(g, drop=ds_cols("Calendar") - {YEAR})),
    (YEAR, MONTH),
)
m(
    "D-033",
    "DIVIDE([Total revenue], CALCULATE([Total revenue], ALLEXCEPT(Calendar, Calendar[Year])))",
    "Share within year, the example of the specification.",
    lambda g: div(rev(g.rows), rev(ctx(g, drop=ds_cols("Calendar") - {YEAR}))),
    (YEAR, QUARTER),
)
m(
    "D-034",
    "CALCULATE([Total revenue], ALLEXCEPT(Calendar, Calendar[Year]))",
    "ALLEXCEPT acts on one dataset: the region group stays.",
    lambda g: rev(ctx(g, drop=ds_cols("Calendar") - {YEAR})),
    (YEAR, REGION),
)
# order of modifiers
m(
    "D-036",
    'CALCULATE([Total revenue], Sales[Region] = "West", REMOVEFILTERS(Sales[Region]))',
    "Removals first, then additions (rule 1): West wins although REMOVEFILTERS is written last.",
    lambda g: rev(ctx(g, drop={REGION}, add=(west,))),
    (REGION,),
)
m(
    "D-038",
    'CALCULATE([Total revenue], ALL(), Sales[Region] = "West")',
    "ALL() then West: West over all years, the visual year filter is gone.",
    lambda g: rev(ctx(g, drop="*", add=(west,))),
    (),
    (("Calendar[Year] = 2023", (YEAR,), eq(YEAR, 2023)),),
)
m(
    "D-039",
    "CALCULATE([Total revenue], Calendar[Year] = 2024, ALL())",
    "Removals first: ALL() does not remove the year filter written before it.",
    lambda g: rev(ctx(g, drop="*", add=(eq(YEAR, 2024),))),
    (REGION,),
)
# nesting
m(
    "D-040",
    'CALCULATE(CALCULATE([Total revenue], Sales[Region] = "West"), Calendar[Year] = 2024)',
    "Nested: West and 2024.",
    lambda g: rev(ctx(g, drop={YEAR, REGION}, add=(west, eq(YEAR, 2024)))),
    (),
)
m(
    "D-041",
    'CALCULATE(CALCULATE([Total revenue], Sales[Region] = "East"), Sales[Region] = "West")',
    "The inner modifier replaces the outer one.",
    lambda g: rev(ctx(g, drop={REGION}, add=(east,))),
    (),
)
m(
    "D-042",
    'CALCULATE(CALCULATE([Total revenue], KEEPFILTERS(Sales[Region] = "East")), Sales[Region] = "West")',
    "KEEPFILTERS intersects with the outer West: empty.",
    lambda g: rev(ctx(g, add=(west, east))),
    (),
)
m(
    "D-043",
    "CALCULATE(" * 8 + "[Total revenue]" + ", ALL())" * 8,
    "Eight levels of CALCULATE are allowed (rule 4).",
    lambda g: rev(ctx(g, drop="*")),
    (),
)
e(
    "D-044",
    "CALCULATE(" * 9 + "[Total revenue]" + ", ALL())" * 9,
    "E_DEPTH",
    "Nine levels are rejected (rule 4).",
)
m(
    "D-045",
    "CALCULATE([Revenue West], Calendar[Year] = 2023)",
    "A measure that itself contains CALCULATE, in an outer CALCULATE.",
    lambda g: rev(ctx(g, drop={YEAR, REGION}, add=(west, eq(YEAR, 2023)))),
    (),
)
m(
    "D-046",
    "[Revenue West]",
    "The measure used in a group by the replaced column.",
    lambda g: rev(ctx(g, drop={REGION}, add=(west,))),
    (REGION,),
    gap="G1",
)
m(
    "D-047",
    'DIVIDE(CALCULATE([Order count], Sales[Region] = "West"), CALCULATE([Order count], ALL()))',
    "Ratio of two contexts in one expression.",
    lambda g: div(len(ctx(g, add=(west,), drop={REGION})), len(ctx(g, drop="*"))),
    (YEAR,),
)
m(
    "D-048",
    'CALCULATE([Average basket], Sales[Status] = "Paid")',
    "A ratio measure evaluated in a context: numerator and denominator both in it.",
    lambda g: div(rev(ctx(g, add=(eq(STATUS, "Paid"),))), len(ctx(g, add=(eq(STATUS, "Paid"),)))),
    (REGION,),
)
m(
    "D-049",
    'CALCULATE(COUNTROWS(Customers), Customers[Country] = "FR")',
    "A dimension aggregate under a modifier on its own dataset: 3 French customers.",
    lambda g: sum(1 for c in g.model.customers if c[COUNTRY] == "FR"),
    (),
)
m(
    "D-050",
    'CALCULATE(COUNTROWS(Customers), Sales[Region] = "West")',
    "A modifier on Sales does not reach Customers: 8.",
    lambda g: len(g.model.customers),
    (),
)
m(
    "D-051",
    'CALCULATE([Total revenue], Customers[Segment] = "Retail", Products[Category] = "Hardware")',
    "Modifiers on two dimensions.",
    lambda g: rev(ctx(g, add=(eq(SEGMENT, "Retail"), eq(CATEGORY, "Hardware")))),
    (YEAR,),
)
e(
    "D-055",
    "CALCULATE([Total revenue], [Total revenue] > 100)",
    "E_MEASURE_IN_ROW",
    "Rule 5: a modifier is a row expression and cannot call a measure.",
)
e(
    "D-056",
    "CALCULATE([Total revenue], Sales[Amount] > AVERAGE(Sales[Amount]))",
    "E_MEASURE_IN_ROW",
    "A modifier that aggregates: not allowed by rule 5 read strictly, DAX allows it. The specification does not say.",
    gap="G7",
)
e(
    "D-057",
    "CALCULATE([Total revenue], REMOVEFILTERS())",
    "E_ARITY",
    "REMOVEFILTERS needs a column or a dataset.",
)
e("D-058", "CALCULATE([Total revenue], Nope[x] = 1)", "E_NAME", "Unknown dataset in a modifier.")
e(
    "D-059",
    "CALCULATE(Sales[Amount], ALL())",
    "E_CONTEXT",
    "A bare column is not allowed outside an aggregation function (Where expressions are used).",
)
e(
    "D-060",
    "SUM([Amount])",
    "E_CONTEXT",
    "An unqualified column in an aggregate expression: the owning dataset of a measure is not defined.",
    gap="G11",
)
