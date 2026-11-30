# SPDX-License-Identifier: AGPL-3.0-or-later
# ruff: noqa: E501
# Justification: E501 - prose reasons and SQL snippets stay on one line, so that a case reads as one statement
"""Reference cases: period functions (PREVIOUSPERIOD, SAMEPERIODLASTYEAR, PARALLELPERIOD,
DATESBETWEEN, YTD, QTD, MTD) on the model's date table, alone and with other modifiers.

The expected dates are listed in plain Python from the calendar rows, never from SQL."""

from datetime import date
from typing import Any

import cases_agg as agg
from casebase import Case, ctx, dates0, in_dates
from cases_agg import MONTH, QUARTER, REGION, YEAR, e, eq, m
from oracle import add_months, day_range, div, month_index, rev

CASES: list[Case] = []
DATE = "Calendar.Date"
YM = "Calendar.YearMonth"
west = eq(REGION, "West")


def add(cid: str, *args: Any, **kwargs: Any) -> None:
    m(cid, *args, **kwargs)
    CASES.append(agg.CASES.pop())


def err(cid: str, *args: Any, **kwargs: Any) -> None:
    e(cid, *args, **kwargs)
    CASES.append(agg.CASES.pop())


def shifted(g: Any, months: int) -> list[date]:
    return [add_months(d, months) for d in dates0(g)]


def whole_months(g: Any, shift: int) -> list[date]:
    wanted = {month_index(d) + shift for d in dates0(g)}
    return [c[DATE] for c in g.model.calendar if month_index(c[DATE]) in wanted]


def whole_units(g: Any, months: int, unit_months: int) -> list[date]:
    """Calendar days of the whole units (1 = month, 3 = quarter, 12 = year) containing the shifted days."""

    def unit(d: date) -> int:
        return (d.year * 12 + d.month - 1) // unit_months

    wanted = {unit(add_months(d, months)) for d in dates0(g)}
    return [c[DATE] for c in g.model.calendar if unit(c[DATE]) in wanted]


def to_date(g: Any, first_of: str) -> list[date]:
    out: set[date] = set()
    for _ in [0]:
        days = dates0(g)
        if not days:
            return []
        end = max(days)
        start = {
            "year": date(end.year, 1, 1),
            "quarter": date(end.year, 3 * ((end.month - 1) // 3) + 1, 1),
            "month": date(end.year, end.month, 1),
        }[first_of]
        out = {c[DATE] for c in g.model.calendar if start <= c[DATE] <= end}
    return sorted(out)


# ---------------------------------------------------------------- same period last year
add(
    "P-001",
    "CALCULATE([Total revenue], SAMEPERIODLASTYEAR())",
    "Revenue of the previous year: 2023 has none (empty), 2024 shows 2023's 66,510.",
    lambda g: rev(in_dates(g, shifted(g, -12))),
    (YEAR,),
)
add(
    "P-002",
    "CALCULATE([Total revenue], SAMEPERIODLASTYEAR())",
    "Each month shows the same month a year earlier.",
    lambda g: rev(in_dates(g, shifted(g, -12))),
    (YEAR, MONTH),
)
add(
    "P-003",
    "CALCULATE([Total revenue], SAMEPERIODLASTYEAR())",
    "Each quarter shows the same quarter a year earlier.",
    lambda g: rev(in_dates(g, shifted(g, -12))),
    (YEAR, QUARTER),
)
add(
    "P-004",
    "CALCULATE([Total revenue], SAMEPERIODLASTYEAR())",
    "Filters outside the date table stay: West only.",
    lambda g: rev(in_dates(g, shifted(g, -12), add=())),
    (YEAR,),
    (('Sales[Region] = "West"', (REGION,), west),),
)
add(
    "P-005",
    "CALCULATE([Total revenue], SAMEPERIODLASTYEAR())",
    "A group column outside the date table stays bound to its row.",
    lambda g: rev(in_dates(g, shifted(g, -12))),
    (REGION, YEAR),
)
add(
    "P-006",
    "CALCULATE([Total revenue], SAMEPERIODLASTYEAR())",
    "No date group: the period is the whole calendar, shifted a year back; the sales of 2022 do not exist, so this is 2023's revenue.",
    lambda g: rev(in_dates(g, shifted(g, -12))),
    (),
    gap="G5",
)
add(
    "P-007",
    "[Growth]",
    "Growth: 2023 has no previous year, DIVIDE gives empty; 2024 is (59,490 - 66,510) / 66,510.",
    lambda g: div(
        (rev(g.rows) or 0) - (rev(in_dates(g, shifted(g, -12))) or 0),
        rev(in_dates(g, shifted(g, -12))),
    ),
    (YEAR,),
)
add(
    "P-008",
    "[Growth]",
    "Growth per quarter against the same quarter a year earlier.",
    lambda g: div(
        (rev(g.rows) or 0) - (rev(in_dates(g, shifted(g, -12))) or 0),
        rev(in_dates(g, shifted(g, -12))),
    ),
    (YEAR, QUARTER),
)
add(
    "P-009",
    "[Revenue last year]",
    "Grouped by month number only: each month of both years, a year back.",
    lambda g: rev(in_dates(g, shifted(g, -12))),
    (MONTH,),
    gap="G5",
)
add(
    "P-010",
    'CALCULATE([Total revenue], SAMEPERIODLASTYEAR(), Sales[Region] = "West")',
    "A period and a filter in the same CALCULATE.",
    lambda g: rev(in_dates(g, shifted(g, -12), add=(west,), drop={REGION})),
    (YEAR, MONTH),
)
add(
    "P-011",
    "CALCULATE([Total revenue], SAMEPERIODLASTYEAR())",
    "Leap day: Feb 29, 2024 maps to Feb 28, 2023 (Excel's EDATE clamps the same way).",
    lambda g: rev(in_dates(g, [date(2023, 2, 28)])),
    (DATE,),
    (("Calendar[Date] = DATE(2024, 2, 29)", (DATE,), lambda r: r[DATE] == date(2024, 2, 29)),),
    gap="G5",
)
# ---------------------------------------------------------------- parallel and previous period
add(
    "P-012",
    'CALCULATE([Total revenue], PARALLELPERIOD(-1, "month"))',
    "The previous complete month, also across a year boundary (January 2024 gets December 2023).",
    lambda g: rev(in_dates(g, whole_units(g, -1, 1))),
    (YEAR, MONTH),
    gap="G5",
)
add(
    "P-013",
    'CALCULATE([Total revenue], PARALLELPERIOD(-1, "quarter"))',
    "The previous complete quarter.",
    lambda g: rev(in_dates(g, whole_units(g, -3, 3))),
    (YEAR, QUARTER),
    gap="G5",
)
add(
    "P-014",
    'CALCULATE([Total revenue], PARALLELPERIOD(-1, "year"))',
    "A month grouped row shows the whole previous year (DAX): the unit, not the context, decides the extent.",
    lambda g: rev(in_dates(g, whole_units(g, -12, 12))),
    (YEAR, MONTH),
    gap="G5",
)
add(
    "P-015",
    'CALCULATE([Total revenue], PARALLELPERIOD(1, "year"))',
    "A positive count looks forward: 2023 shows 2024.",
    lambda g: rev(in_dates(g, whole_units(g, 12, 12))),
    (YEAR,),
    gap="G5",
)
add(
    "P-016",
    "CALCULATE([Total revenue], PREVIOUSPERIOD())",
    "At month grain the previous period is the previous month, January 2024 giving December 2023.",
    lambda g: rev(in_dates(g, whole_months(g, -1))),
    (YEAR, MONTH),
    gap="G5",
)
add(
    "P-017",
    "CALCULATE([Total revenue], PREVIOUSPERIOD())",
    "At quarter grain, the previous quarter.",
    lambda g: rev(in_dates(g, whole_units(g, -3, 3))),
    (YEAR, QUARTER),
    gap="G5",
)
add(
    "P-018",
    "CALCULATE([Total revenue], PREVIOUSPERIOD())",
    "At year grain, the previous year.",
    lambda g: rev(in_dates(g, whole_units(g, -12, 12))),
    (YEAR,),
    gap="G5",
)
add(
    "P-019",
    "CALCULATE([Total revenue], PREVIOUSPERIOD(2))",
    "Two months back.",
    lambda g: rev(in_dates(g, whole_months(g, -2))),
    (YEAR, MONTH),
    gap="G5",
)
add(
    "P-020",
    "CALCULATE([Total revenue], PREVIOUSPERIOD())",
    "Grouped by the text YearMonth ('2023-01'), the grain is the month too.",
    lambda g: rev(in_dates(g, whole_months(g, -1))),
    (YM,),
    gap="G5",
)
err(
    "P-021",
    "CALCULATE([Total revenue], PREVIOUSPERIOD())",
    "E_PERIOD_GRAIN",
    "No date column in the groups: 'previous period' has no grain. The specification does not say what the period is.",
    gap="G5",
)
# ---------------------------------------------------------------- to date
add(
    "P-022",
    "CALCULATE([Total revenue], YTD())",
    "Year to date at the end of each month.",
    lambda g: rev(in_dates(g, to_date(g, "year"))),
    (YEAR, MONTH),
)
add(
    "P-023",
    "CALCULATE([Total revenue], YTD())",
    "Year to date at the end of each quarter.",
    lambda g: rev(in_dates(g, to_date(g, "year"))),
    (YEAR, QUARTER),
)
add(
    "P-024",
    "CALCULATE([Total revenue], YTD())",
    "At year grain the whole year.",
    lambda g: rev(in_dates(g, to_date(g, "year"))),
    (YEAR,),
)
add(
    "P-025",
    "CALCULATE([Total revenue], QTD())",
    "Quarter to date at the end of each month.",
    lambda g: rev(in_dates(g, to_date(g, "quarter"))),
    (YEAR, MONTH),
)
add(
    "P-026",
    "CALCULATE([Total revenue], MTD())",
    "Month to date at each day: a running total inside the month.",
    lambda g: rev(in_dates(g, to_date(g, "month"))),
    (DATE,),
)
add(
    "P-027",
    "[Revenue YTD]",
    "A model measure that uses YTD, with a filter outside the date table.",
    lambda g: rev(in_dates(g, to_date(g, "year"))),
    (YEAR, MONTH),
    (('Sales[Region] = "West"', (REGION,), west),),
)
add(
    "P-028",
    "CALCULATE([Total revenue], YTD())",
    "A filter on the date table (first half) fixes the end of the period at June 30.",
    lambda g: rev(in_dates(g, to_date(g, "year"))),
    (YEAR,),
    (("Calendar[Month] <= 6", (MONTH,), lambda r: r[MONTH] <= 6),),
)
err(
    "P-029",
    'CALCULATE([Total revenue], YTD("6-30"))',
    "E_UNSUPPORTED",
    "YTD takes an optional year-end argument; its format is not specified, so no expected value can be derived (Throwaway compiler does not accept it).",
    gap="G14",
)
# ---------------------------------------------------------------- between and combinations
add(
    "P-030",
    "CALCULATE([Total revenue], DATESBETWEEN(DATE(2023, 3, 1), DATE(2023, 5, 31)))",
    "A fixed range per region.",
    lambda g: rev(in_dates(g, day_range(date(2023, 3, 1), date(2023, 5, 31)))),
    (REGION,),
)
add(
    "P-031",
    "CALCULATE([Total revenue], DATESBETWEEN(DATE(2023, 3, 1), DATE(2023, 5, 31)))",
    "DATESBETWEEN replaces the filter on the date table: the visual year 2024 is gone.",
    lambda g: rev(in_dates(g, day_range(date(2023, 3, 1), date(2023, 5, 31)))),
    (),
    (("Calendar[Year] = 2024", (YEAR,), eq(YEAR, 2024)),),
)
add(
    "P-032",
    'CALCULATE([Total revenue], DATESBETWEEN(DATE(2024, 1, 1), DATE(2024, 2, 29)), Sales[Region] = "West")',
    "A range and a region filter, 2024 is a leap year so 60 days.",
    lambda g: rev(
        in_dates(g, day_range(date(2024, 1, 1), date(2024, 2, 29)), add=(west,), drop={REGION})
    ),
    (),
)
add(
    "P-033",
    "CALCULATE([Revenue YTD], SAMEPERIODLASTYEAR())",
    "Outer period first, inner YTD on it: year to date as of the same month a year earlier.",
    lambda g: rev(
        in_dates(
            g,
            [
                c[DATE]
                for c in g.model.calendar
                if date(max(add_months(d, -12) for d in dates0(g)).year, 1, 1)
                <= c[DATE]
                <= max(add_months(d, -12) for d in dates0(g))
            ],
        )
    ),
    (YEAR, MONTH),
)
add(
    "P-034",
    "CALCULATE([Revenue last year], YTD())",
    "Outer YTD first, inner year-back on it.",
    lambda g: rev(
        in_dates(
            g,
            [
                add_months(c[DATE], -12)
                for c in g.model.calendar
                if date(max(dates0(g)).year, 1, 1) <= c[DATE] <= max(dates0(g))
            ],
        )
    ),
    (YEAR, MONTH),
)
add(
    "P-035",
    "CALCULATE(CALCULATE([Total revenue], ALL()), YTD())",
    "ALL() inside removes the period of the outer modifier: grand total.",
    lambda g: rev(ctx(g, drop="*")),
    (YEAR, MONTH),
)
add(
    "P-036",
    "CALCULATE([Total revenue], ALL(), YTD())",
    "Removals first: ALL() clears the grouping, then YTD of the whole calendar is the last year's YTD at Dec 31, 2024: 2024's revenue.",
    lambda g: rev(ctx(g, drop="*", add=(eq(YEAR, 2024),))),
    (YEAR, MONTH),
    gap="G5",
)
add(
    "P-037",
    "CALCULATE([Total revenue], SAMEPERIODLASTYEAR(), REMOVEFILTERS(Calendar))",
    "Removal first, then the period on an unfiltered date table: the shifted whole calendar.",
    lambda g: rev(in_dates(g, [add_months(c[DATE], -12) for c in g.model.calendar])),
    (REGION,),
)
