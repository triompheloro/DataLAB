# SPDX-License-Identifier: AGPL-3.0-or-later
# ruff: noqa: E501
# Justification: E501 - prose reasons and SQL snippets stay on one line, so that a case reads as one statement
"""Reference cases, row context: calculated columns and filters evaluated once per row.

Every expected value is a plain-Python function of the row, written from the specification
(Excel's rule where the specification says "as Excel"), never from the compiler's output.
"""

import math
from datetime import date, timedelta
from typing import Any

from casebase import Case

CASES: list[Case] = []


def col(cid: str, dataset: str, expr: str, fn: Any, why: str, gap: str = "") -> None:
    CASES.append(Case(cid, "column", expr, why, dataset=dataset, oracle=fn, gap=gap))


def flt(cid: str, dataset: str, expr: str, fn: Any, why: str, gap: str = "") -> None:
    CASES.append(Case(cid, "filter", expr, why, dataset=dataset, oracle=fn, gap=gap))


def err(cid: str, dataset: str, expr: str, code: str, why: str, gap: str = "") -> None:
    CASES.append(Case(cid, "error", expr, why, dataset=dataset, code=code, gap=gap, row=True))


def excel_round(x: float, digits: int) -> float:
    """Excel's ROUND: half away from zero, on the decimal value (via repr, not on the binary one)."""
    scale = 10**digits
    shifted = float(repr(x)) * scale
    return math.copysign(math.floor(abs(shifted) + 0.5), x) / scale


def excel_trim(text: str) -> str:
    return (
        " ".join(text.split(" ")).strip(" ")
        if "  " not in text
        else " ".join(w for w in text.split(" ") if w)
    )


# ------------------------------------------------------------------ arithmetic and empty values
col(
    "R-001",
    "Sales",
    "[Quantity] * [UnitPrice]",
    lambda r: r["Sales.Quantity"] * r["Sales.UnitPrice"],
    "Plain product of two integer columns; equals the stored Amount by construction of the model.",
)
col(
    "R-002",
    "Sales",
    "[Amount] * (1 - [DiscountPct] / 100)",
    lambda r: r["Sales.Amount"] * (1 - (r["Sales.DiscountPct"] or 0) / 100),
    "Empty is 0 in arithmetic (Types, Conversions): a row without discount keeps its full amount.",
)
col(
    "R-005",
    "Sales",
    "-[Quantity] ^ 2",
    lambda r: r["Sales.Quantity"] ** 2,
    "Unary minus binds tighter than ^ (Grammar): (-q)^2, as in Excel, so the result is positive.",
)
col(
    "R-006",
    "Products",
    "2 ^ 3 ^ 2",
    lambda r: 64,
    "^ is left to right (Grammar, precedence): (2^3)^2 = 64, not 2^9.",
)
col(
    "R-008",
    "Products",
    "10 / ([ListPrice] - 30)",
    lambda r: None if r["Products.ListPrice"] == 30 else 10 / (r["Products.ListPrice"] - 30),
    "Division by zero in a dataset is empty with a warning (Errors in datasets): product 3 has price 30.",
)
col(
    "R-011",
    "Products",
    "DIVIDE([UnitCost], [ListPrice] - 30)",
    lambda r: (
        None
        if r["Products.ListPrice"] == 30
        else r["Products.UnitCost"] / (r["Products.ListPrice"] - 30)
    ),
    "DIVIDE without `otherwise` is empty on a zero divisor.",
)
col("R-015", "Products", "TRUNC(-2.5)", lambda r: -2, "TRUNC removes the fraction: -2.")
col("R-016", "Products", "ROUND(2.5, 0)", lambda r: 3, "ROUND is half away from zero.")
col(
    "R-018",
    "Products",
    "ROUND(1234.5678, -2)",
    lambda r: 1200,
    "A negative digit count rounds to hundreds.",
)
col(
    "R-021",
    "Products",
    "ROUND(1.005, 2)",
    lambda r: 1.01,
    "Excel gives 1.01: it rounds the decimal 1.005, while the 64-bit double nearest to it is 1.00499999999999989. "
    "The specification says both 'Excel's result' and '64-bit floating point'; the two disagree here.",
    gap="G13",
)
col(
    "R-024",
    "Products",
    "SQRT(-1)",
    lambda r: None,
    "A square root of a negative number is an error in a sheet, so empty in a dataset.",
)
# ------------------------------------------------------------------ logic and conditions
col(
    "R-030",
    "Sales",
    'IF([Quantity] >= 3, "bulk", "single")',
    lambda r: "bulk" if r["Sales.Quantity"] >= 3 else "single",
    "Simple condition.",
)
col(
    "R-031",
    "Sales",
    'IF([Region] = "west", 1, 0)',
    lambda r: 1 if r["Sales.Region"] == "West" else 0,
    "Text comparison with = is case-insensitive (Comparisons).",
)
col(
    "R-032",
    "Sales",
    'IFS([Amount] >= 200, "A", [Amount] >= 100, "B", TRUE, "C")',
    lambda r: "A" if r["Sales.Amount"] >= 200 else "B" if r["Sales.Amount"] >= 100 else "C",
    "IFS takes the first true condition.",
)
col(
    "R-034",
    "Sales",
    'SWITCH([Quantity], 1, "one", 2, "two")',
    lambda r: {1: "one", 2: "two"}.get(r["Sales.Quantity"]),
    "SWITCH without a default and without a match is empty (Excel gives #N/A, which is empty in a dataset).",
)
col(
    "R-036",
    "Sales",
    "ISBLANK([Status])",
    lambda r: r["Sales.Status"] is None,
    "ISBLANK is true exactly for empty values.",
)
col(
    "R-040",
    "Sales",
    "IFERROR([Amount] / ([Quantity] - 3), -1)",
    lambda r: -1 if r["Sales.Quantity"] == 3 else r["Sales.Amount"] / (r["Sales.Quantity"] - 3),
    "Division by zero is empty in a dataset and IFERROR replaces it (Errors in datasets).",
)
col(
    "R-041",
    "Sales",
    "IFERROR([DiscountPct], -1)",
    lambda r: -1 if r["Sales.DiscountPct"] is None else r["Sales.DiscountPct"],
    "IFERROR on a value that is empty because the data is empty, not because of an error: in a dataset the two are "
    "indistinguishable, the specification does not say which wins.",
    gap="G4",
)
col(
    "R-042",
    "Sales",
    'IF([Quantity] > 4, "max")',
    lambda r: "max" if r["Sales.Quantity"] > 4 else None,
    "IF without else: empty in a dataset (Excel gives FALSE; the specification does not say).",
    gap="G4",
)
col(
    "R-044",
    "Sales",
    '"3" + [Quantity]',
    lambda r: 3 + r["Sales.Quantity"],
    "Text that looks like a number becomes a number in arithmetic (Conversions).",
)
col(
    "R-045",
    "Sales",
    '"abc" + [Quantity]',
    lambda r: None,
    "A conversion that fails is empty in a dataset (Conversions).",
)
# ------------------------------------------------------------------ text
col(
    "R-050",
    "Sales",
    '[Region] & "-" & [Status]',
    lambda r: r["Sales.Region"] + "-" + (r["Sales.Status"] or ""),
    'Empty is "" with & (Conversions).',
)
col(
    "R-058",
    "Customers",
    'TRIM("  a   b ")',
    lambda r: "a b",
    "TRIM removes outer spaces and collapses inner runs to one (Excel).",
)
col(
    "R-063",
    "Customers",
    'CONTAINS([Name], "customer")',
    lambda r: False,
    "Case sensitivity of CONTAINS is not specified; Excel's FIND is case-sensitive, SEARCH is not.",
    gap="G8",
)
col(
    "R-067",
    "Customers",
    '[Country] < "FR"',
    lambda r: r["Customers.Country"].lower() < "fr",
    "Ordering of text is case-insensitive too: DE < fr.",
)


# ------------------------------------------------------------------ dates (Calendar rows, 731 days)
def sunday_first(d: date) -> int:
    return (d.weekday() + 1) % 7 + 1


def eomonth(d: date, months: int) -> date:
    index = d.year * 12 + d.month - 1 + months
    year, month = divmod(index, 12)
    first_next = date(year + (month + 1) // 12, (month + 1) % 12 + 1, 1)
    return first_next - timedelta(days=1)


def edate(d: date, months: int) -> date:
    index = d.year * 12 + d.month - 1 + months
    year, month = divmod(index, 12)
    month += 1
    last = eomonth(date(year, month, 1), 0).day
    return date(year, month, min(d.day, last))


col(
    "R-072",
    "Calendar",
    "EOMONTH([Date], 0)",
    lambda r: eomonth(r["Calendar.Date"], 0),
    "Last day of the month, including February 29, 2024.",
)
col(
    "R-073",
    "Calendar",
    "EDATE([Date], 1)",
    lambda r: edate(r["Calendar.Date"], 1),
    "Same day next month, clamped to the month's last day (Jan 31 gives Feb 28/29).",
)
col(
    "R-074",
    "Calendar",
    "DATE(2024, 14, 1)",
    lambda r: date(2025, 2, 1),
    "Months beyond 12 roll over into the next year, as in Excel.",
)
col(
    "R-075",
    "Calendar",
    "DATE(2023, 2, 30)",
    lambda r: date(2023, 3, 2),
    "Days beyond the month roll over: Feb 30, 2023 is Mar 2.",
)
col(
    "R-077",
    "Calendar",
    "[Date] - DATE(2023, 1, 1)",
    lambda r: (r["Calendar.Date"] - date(2023, 1, 1)).days,
    "date2 - date1 is a number of days.",
)
col(
    "R-079",
    "Calendar",
    'DATEDIF(DATE(2023, 1, 31), [Date], "M")',
    lambda r: (
        max(
            0,
            (r["Calendar.Date"].year - 2023) * 12
            + r["Calendar.Date"].month
            - 1
            - (1 if r["Calendar.Date"].day < 31 else 0),
        )
        if r["Calendar.Date"] >= date(2023, 1, 31)
        else None
    ),
    "Complete months between Jan 31, 2023 and the date: a month is complete only when the day of month is reached, and "
    "a date before the start is an error, so empty.",
    gap="G12",
)
# ------------------------------------------------------------------ relationships
col(
    "R-085",
    "Sales",
    'RELATED(Customers[Country]) & "/" & [Region]',
    lambda r: (r["Customers.Country"] or "") + "/" + r["Sales.Region"],
    'RELATED follows the many-to-one relationship; the order without customer gets empty, which is "" with &.',
)
# ------------------------------------------------------------------ filters (a row expression as predicate)
flt(
    "F-001",
    "Sales",
    'AND([Region] = "West", [Quantity] > 2)',
    lambda r: r["Sales.Region"] == "West" and r["Sales.Quantity"] > 2,
    "A filter keeps the rows where the expression is true.",
)
flt(
    "F-003",
    "Sales",
    '[Status] <> "Paid"',
    lambda r: r["Sales.Status"] != "Paid",
    'Does an empty status differ from "Paid"? Excel says yes for a blank cell; SQL says unknown.',
    gap="G3",
)
flt(
    "F-004",
    "Sales",
    "[DiscountPct] = 0",
    lambda r: r["Sales.DiscountPct"] == 0,
    "Is an empty discount equal to 0? Excel says yes (empty is 0); the specification says empty is 0 only 'in arithmetic'.",
    gap="G3",
)
flt(
    "F-007",
    "Sales",
    '[Quantity] = "3"',
    lambda r: False,
    "A number never equals text; values of different types order numbers < text < booleans (Comparisons).",
)
flt(
    "F-008",
    "Sales",
    '[Quantity] < "3"',
    lambda r: True,
    "A number is smaller than any text (ordering of types).",
)
flt(
    "F-010",
    "Customers",
    'USERINGROUP("analysts")',
    lambda r: False,
    "Without a security context the user is in no group.",
)
# ------------------------------------------------------------------ errors in row context
err(
    "E-001",
    "Sales",
    "SUM([Amount])",
    "E_CONTEXT",
    "An aggregation in a calculated column: the specification lists aggregations for 'a column or row expression over the current group' only; a row expression cannot aggregate.",
    gap="G17",
)
err(
    "E-002",
    "Sales",
    "[Total revenue] * 2",
    "E_MEASURE_IN_ROW",
    "Rule 5: a row expression cannot call a measure.",
)
err("E-003", "Sales", "[Nope]", "E_NAME", "Unknown name: rejected with the name (FR-EXPR-009).")
err("E-004", "Sales", "Sales[Nope]", "E_NAME", "Unknown column.")
err(
    "E-005",
    "Customers",
    "RELATED(Sales[Amount])",
    "E_RELATED",
    "RELATED follows a relationship from the many side to the one side only.",
)
err("E-006", "Sales", "IF([Quantity] > 1", "E_SYNTAX", "Missing closing parenthesis.")
err(
    "E-007",
    "Sales",
    "IF([Quantity] > 1)",
    "E_ARITY",
    "Wrong argument count is reported before execution (Type checking).",
)
err("E-008", "Sales", "NOSUCHFN([Quantity])", "E_NAME", "Unknown function.")
err(
    "E-009",
    "Sales",
    "CALCULATE([Amount], ALL())",
    "E_CONTEXT",
    "CALCULATE is for aggregate context only (availability D, aggregate).",
)
err("E-010", "Sales", "ALL()", "E_CONTEXT", "A modifier outside CALCULATE is meaningless.")
