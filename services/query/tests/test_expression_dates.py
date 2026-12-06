# SPDX-License-Identifier: AGPL-3.0-or-later
"""The date and time functions of the row context, compiled by `dl-expr` and run by DuckDB,
against the expected values of an independent oracle (`exproracle_dates`): FR-EXPR-004, WP-M2-07
acceptance criteria 1 and 2. The fixtures hold month ends, leap days, the turn of the year, the
ends of the calendar and the hours of the changes of daylight saving time."""

import datetime as dt
from collections.abc import Callable
from pathlib import Path
from typing import Any

import duckdb
import pytest
from datalab_common.errors import ValidationFailedError

from . import exproracle_dates as o
from .exprkit import Columns, compile_plan, evaluate, run_plan, write_table
from .exproracle import expected

DATE = dt.date
DATES: list[dt.date | None] = [
    None,
    DATE(2024, 1, 31),
    DATE(2024, 2, 29),
    DATE(2023, 2, 28),
    DATE(2023, 12, 31),
    DATE(2024, 12, 30),
    DATE(2021, 1, 3),
    DATE(2000, 2, 29),
    DATE(1900, 3, 1),
    DATE(2024, 3, 31),
    DATE(2024, 10, 27),
    DATE(9999, 12, 31),
    DATE(1, 1, 1),
    DATE(2023, 1, 1),
    DATE(2026, 12, 6),
    DATE(2024, 6, 15),
    DATE(2100, 2, 28),
]
OTHERS: list[dt.date | None] = [
    DATE(2024, 1, 1),
    DATE(2024, 2, 28),
    DATE(2024, 3, 31),
    DATE(2024, 2, 27),
    DATE(2024, 3, 1),
    DATE(2025, 1, 5),
    DATE(2021, 1, 1),
    DATE(2001, 2, 28),
    DATE(1900, 2, 28),
    DATE(2025, 3, 31),
    DATE(2024, 10, 27),
    DATE(9999, 1, 1),
    DATE(2024, 1, 1),
    DATE(2023, 1, 1),
    None,
    DATE(2024, 6, 14),
    DATE(2104, 2, 29),
]
MONTHS = [0, 1, -1, 12, 13, -13, 1, 2, -25, 6, 1, 1, -1, 0, 3, 120, -1200]
UNITS = ["Y", "m", "d", "YM", "y", "MD", "x", "ym", "M", "D", "YD", "Y", "", None, "M", "d", "y"]
ROWS: list[dict[str, Any]] = [
    {"d": a, "e": b, "m": c, "u": u}
    for a, b, c, u in zip(DATES, OTHERS, MONTHS, UNITS, strict=True)
]
COLUMNS: Columns = {
    "d": ("date", [r["d"] for r in ROWS]),
    "e": ("date", [r["e"] for r in ROWS]),
    "m": ("integer", [r["m"] for r in ROWS]),
    "u": ("text", [r["u"] for r in ROWS]),
}
Case = tuple[str, Callable[[dict[str, Any]], Any]]


@pytest.fixture(scope="module")
def root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("dates")


@pytest.fixture(scope="module")
def table(root: Path) -> Any:
    return write_table(root, COLUMNS)


def same(got: Any, want: Any) -> bool:
    if isinstance(want, float) and isinstance(got, float):
        return abs(got - want) <= 1e-12 * max(1.0, abs(want))
    return bool(got == want)


def verify(
    root: Path, table: Any, text: str, function: Callable[[dict[str, Any]], Any], rows: Any = None
) -> None:
    rows = rows or ROWS
    values, failures = expected(rows, function)
    outcome = evaluate(root, text, COLUMNS, source=table)
    assert len(outcome.values) == len(values)
    for row, (got, want) in enumerate(zip(outcome.values, values, strict=True)):
        assert same(got, want), f"{text} row {row} {rows[row]}: got {got!r}, expected {want!r}"
    assert outcome.warnings == failures, text


def part(function: Callable[[dt.date], Any]) -> Callable[[dict[str, Any]], Any]:
    return lambda r: None if r["d"] is None else function(r["d"])


CASES: list[Case] = [
    # Parts.
    ("YEAR([d])", part(lambda d: d.year)),
    ("MONTH([d])", part(lambda d: d.month)),
    ("DAY([d])", part(lambda d: d.day)),
    ("QUARTER([d])", part(lambda d: (d.month - 1) // 3 + 1)),
    ('YEAR("2024-02-29")', lambda r: 2024),
    # Building.
    (
        "DATE(YEAR([d]), MONTH([d]), DAY([d]))",
        lambda r: o.date_of(*((r["d"].year, r["d"].month, r["d"].day) if r["d"] else (None,) * 3)),
    ),
    ("DATE(2024, 14, 1)", lambda r: dt.date(2025, 2, 1)),
    ("DATE(2023, 2, 30)", lambda r: dt.date(2023, 3, 2)),
    ("DATE(2024, 0, 0)", lambda r: dt.date(2023, 11, 30)),
    ("DATE(2024, -11, 1)", lambda r: dt.date(2023, 1, 1)),
    ("DATE(2024, 1, [m] * 400)", lambda r: o.date_of(2024, 1, o.n(r["m"]) * 400)),
    ("DATE(9999, 12, 31 + [m])", lambda r: o.date_of(9999, 12, 31 + o.n(r["m"]))),
    ("DATE(10000, 1, 1)", lambda r: o.date_of(10000, 1, 1)),
    ("DATE(0, 1, 1)", lambda r: o.date_of(0, 1, 1)),
    ("DATE(1, 1, 1 - [m])", lambda r: o.date_of(1, 1, 1 - o.n(r["m"]))),
    ("DATE(9223372036854775807, 1, 1)", lambda r: o.date_of(9223372036854775807, 1, 1)),
    # Month arithmetic.
    ("EOMONTH([d], [m])", lambda r: o.eomonth(r["d"], r["m"])),
    ("EDATE([d], [m])", lambda r: o.edate(r["d"], r["m"])),
    ("EOMONTH([d], 0)", lambda r: o.eomonth(r["d"], 0)),
    ("EDATE([d], 1)", lambda r: o.edate(r["d"], 1)),
    ("EDATE([d], 12)", lambda r: o.edate(r["d"], 12)),
    ("EDATE([d], 9223372036854775807)", lambda r: o.edate(r["d"], 9223372036854775807)),
    # Differences.
    ('DATEDIF([d], [e], "Y")', lambda r: o.datedif(r["d"], r["e"], "Y")),
    ('DATEDIF([d], [e], "M")', lambda r: o.datedif(r["d"], r["e"], "M")),
    ('DATEDIF([d], [e], "D")', lambda r: o.datedif(r["d"], r["e"], "D")),
    ('DATEDIF([d], [e], "YM")', lambda r: o.datedif(r["d"], r["e"], "YM")),
    ('DATEDIF([e], [d], "m")', lambda r: o.datedif(r["e"], r["d"], "m")),
    ("DATEDIF([e], [d], [u])", lambda r: o.datedif(r["e"], r["d"], r["u"])),
    ("DATEDIF([d], [e], [u])", lambda r: o.datedif(r["d"], r["e"], r["u"])),
    ('DATEDIF(DATE(2023, 1, 31), DATE(2023, 2, 28), "M")', lambda r: 0),
    ('DATEDIF(DATE(2023, 1, 31), DATE(2023, 3, 1), "M")', lambda r: 1),
    ('DATEDIF(DATE(2024, 2, 29), DATE(2025, 2, 28), "Y")', lambda r: 0),
    ('DATEDIF(DATE(2024, 2, 29), DATE(2028, 2, 29), "Y")', lambda r: 4),
    ("DAYS([e], [d])", lambda r: None if None in (r["d"], r["e"]) else (r["e"] - r["d"]).days),
    ("DAYS([d], [e])", lambda r: None if None in (r["d"], r["e"]) else (r["d"] - r["e"]).days),
    ("NETWORKDAYS([d], [e])", lambda r: o.networkdays(r["d"], r["e"])),
    ("NETWORKDAYS([e], [d])", lambda r: o.networkdays(r["e"], r["d"])),
    ("WORKDAY([d], [m])", lambda r: o.workday(r["d"], r["m"])),
    ("WORKDAY([d], 5)", lambda r: o.workday(r["d"], 5)),
    ("WORKDAY([d], -3)", lambda r: o.workday(r["d"], -3)),
    ("WORKDAY([d], 0)", lambda r: r["d"]),
    ("YEARFRAC([d], [e])", lambda r: o.yearfrac(r["d"], r["e"])),
    ("YEARFRAC([d], [e], 0)", lambda r: o.yearfrac(r["d"], r["e"], 0)),
    ("YEARFRAC([d], [e], 1)", lambda r: o.yearfrac(r["d"], r["e"], 1)),
    ("YEARFRAC([e], [d], 2)", lambda r: o.yearfrac(r["e"], r["d"], 2)),
    ("YEARFRAC([d], [e], 3)", lambda r: o.yearfrac(r["d"], r["e"], 3)),
    ("YEARFRAC([d], [e], 4)", lambda r: o.yearfrac(r["d"], r["e"], 4)),
    ("YEARFRAC([d], [e], 5)", lambda r: o.yearfrac(r["d"], r["e"], 5)),
    # Weeks.
    ("WEEKDAY([d])", lambda r: o.weekday(r["d"])),
    ("WEEKDAY([d], 2)", lambda r: o.weekday(r["d"], 2)),
    ("WEEKDAY([d], 3)", lambda r: o.weekday(r["d"], 3)),
    ("WEEKDAY([d], 12)", lambda r: o.weekday(r["d"], 12)),
    ("WEEKDAY([d], 17)", lambda r: o.weekday(r["d"], 17)),
    ("WEEKDAY([d], 4)", lambda r: o.weekday(r["d"], 4)),
    ("WEEKNUM([d])", lambda r: o.weeknum(r["d"])),
    ("WEEKNUM([d], 2)", lambda r: o.weeknum(r["d"], 2)),
    ("WEEKNUM([d], 11)", lambda r: o.weeknum(r["d"], 11)),
    ("WEEKNUM([d], 13)", lambda r: o.weeknum(r["d"], 13)),
    ("WEEKNUM([d], 17)", lambda r: o.weeknum(r["d"], 17)),
    ("WEEKNUM([d], 21)", lambda r: o.weeknum(r["d"], 21)),
    ("WEEKNUM([d], 3)", lambda r: o.weeknum(r["d"], 3)),
    ("ISOWEEKNUM([d])", lambda r: o.isoweeknum(r["d"])),
    # Adding and cutting.
    ('DATEADD([d], [m], "day")', lambda r: o.dateadd(r["d"], r["m"], "day")),
    ('DATEADD([d], [m], "week")', lambda r: o.dateadd(r["d"], r["m"], "week")),
    ('DATEADD([d], [m], "month")', lambda r: o.dateadd(r["d"], r["m"], "month")),
    ('DATEADD([d], [m], "quarter")', lambda r: o.dateadd(r["d"], r["m"], "quarter")),
    ('DATEADD([d], [m], "YEAR")', lambda r: o.dateadd(r["d"], r["m"], "year")),
    ('DATEADD([d], [m], "hour")', lambda r: o.dateadd(r["d"], r["m"], "hour")),
    ('DATEADD([d], 1, "fortnight")', lambda r: o.dateadd(r["d"], 1, "fortnight")),
    (
        'DATEADD([d], 4611686018427387904, "day")',
        lambda r: o.dateadd(r["d"], 4611686018427387904, "day"),
    ),
    ('DATETRUNC([d], "year")', lambda r: o.datetrunc(r["d"], "year")),
    ('DATETRUNC([d], "quarter")', lambda r: o.datetrunc(r["d"], "quarter")),
    ('DATETRUNC([d], "month")', lambda r: o.datetrunc(r["d"], "month")),
    ('DATETRUNC([d], "Week")', lambda r: o.datetrunc(r["d"], "week")),
    ('DATETRUNC([d], "day")', lambda r: o.datetrunc(r["d"], "day")),
    ('DATETRUNC([d], "minute")', lambda r: o.datetrunc(r["d"], "minute")),
    # Names, in English.
    ("MONTHNAME([d])", lambda r: o.month_name(r["d"])),
    ("MONTHNAME([d], TRUE)", lambda r: o.month_name(r["d"], True)),
    ("DAYNAME([d])", lambda r: o.day_name(r["d"])),
    ("DAYNAME([d], TRUE)", lambda r: o.day_name(r["d"], True)),
]


@pytest.mark.req("FR-EXPR-004")
@pytest.mark.parametrize(("text", "function"), CASES, ids=[c[0] for c in CASES])
def test_date_functions_match_the_oracle(root: Path, table: Any, text: str, function: Any) -> None:
    verify(root, table, text, function)


@pytest.mark.req("FR-EXPR-004")
def test_datedif_at_a_month_end_counts_complete_months_only(tmp_path: Path) -> None:
    columns: Columns = {
        "s": ("date", [DATE(2023, 1, 31)] * 5),
        "e": (
            "date",
            [
                DATE(2023, 2, 28),
                DATE(2023, 3, 1),
                DATE(2023, 3, 30),
                DATE(2023, 3, 31),
                DATE(2023, 1, 30),
            ],
        ),
    }
    outcome = evaluate(tmp_path, 'DATEDIF([s], [e], "M")', columns)
    # 31 January to 28 February is 0 months (decision of S3 G12); the end day must reach 31.
    assert outcome.values == [0, 1, 1, 2, None]
    assert outcome.warnings == {"domain": 1}


@pytest.mark.req("FR-EXPR-004")
def test_the_month_and_day_units_that_have_no_definition_yet_fail_and_are_counted(
    tmp_path: Path,
) -> None:
    columns: Columns = {
        "s": ("date", [DATE(2024, 1, 1)] * 2),
        "e": ("date", [DATE(2024, 3, 3)] * 2),
    }
    outcome = evaluate(tmp_path, 'DATEDIF([s], [e], "MD")', columns)
    assert outcome.values == [None, None]
    assert outcome.warnings == {"domain": 2}


# --- Times -------------------------------------------------------------------------------------

TIMES = [
    None,
    dt.time(0, 0, 0),
    dt.time(13, 45, 30),
    dt.time(23, 59, 59),
    dt.time(12, 0, 0, 500000),
]
TIME_COLUMNS: Columns = {
    "tm": ("time", TIMES),
    "h": ("integer", [0, 25, 13, -1, None]),
    "mi": ("integer", [0, 61, 45, -61, 5]),
    "se": ("integer", [0, 3601, 30, 0, None]),
}


@pytest.mark.req("FR-EXPR-004")
def test_the_parts_of_a_time(tmp_path: Path) -> None:
    for text, want in [
        ("HOUR([tm])", [None, 0, 13, 23, 12]),
        ("MINUTE([tm])", [None, 0, 45, 59, 0]),
        ("SECOND([tm])", [None, 0, 30, 59, 0]),
    ]:
        assert evaluate(tmp_path, text, TIME_COLUMNS).values == want, text


@pytest.mark.req("FR-EXPR-004")
def test_time_builds_a_time_of_the_day_and_a_negative_total_fails(tmp_path: Path) -> None:
    outcome = evaluate(tmp_path, "TIME([h], [mi], [se])", TIME_COLUMNS)
    assert outcome.values == [
        dt.time(0, 0, 0),
        dt.time(3, 1, 1),  # 25:61:3601 is 27:01:01, taken modulo 24 hours
        dt.time(13, 45, 30),
        None,  # -1:-61:0 is negative
        dt.time(0, 5, 0),
    ]
    assert outcome.warnings == {"domain": 1}


@pytest.mark.req("FR-EXPR-004")
def test_timevalue_reads_24_hour_text(tmp_path: Path) -> None:
    columns: Columns = {
        "s": (
            "text",
            ["13:45", "13:45:30", "00:00:00", "24:00", "7:5", "x", None, "23:59:59.25", "12:60"],
        )
    }
    outcome = evaluate(tmp_path, "TIMEVALUE([s])", columns)
    assert outcome.values == [
        dt.time(13, 45),
        dt.time(13, 45, 30),
        dt.time(0, 0),
        None,
        None,
        None,
        None,
        dt.time(23, 59, 59, 250000),
        None,
    ]
    assert outcome.warnings == {"invalid_conversion": 4}


# --- Text to date, with a format ---------------------------------------------------------------


@pytest.mark.req("FR-EXPR-004")
@pytest.mark.parametrize(
    ("text", "values", "want", "failed"),
    [
        (
            'DATEVALUE([s], "dd/mm/yyyy")',
            ["29/02/2024", "2/9/2024", "31/04/2024", "x", None, "29/02/2023", "01/01/0001"],
            [DATE(2024, 2, 29), DATE(2024, 9, 2), None, None, None, None, DATE(1, 1, 1)],
            3,
        ),
        (
            'TODATE([s], "mmm d, yyyy")',
            ["Feb 29, 2024", "Dec 1, 1999", "Foo 1, 2000"],
            [DATE(2024, 2, 29), DATE(1999, 12, 1), None],
            1,
        ),
        (
            'TODATE([s], "mmmm d yyyy")',
            ["February 29 2024", "March 1 2023"],
            [DATE(2024, 2, 29), DATE(2023, 3, 1)],
            0,
        ),
        (
            'TODATE([s], "yyyy-mm-dd")',
            ["2024-02-29", "2024-2-9", "2024-13-01"],
            [DATE(2024, 2, 29), DATE(2024, 2, 9), None],
            1,
        ),
        (
            "TODATE([s])",
            ["2024-02-29", "2024-02-30", "29/02/2024"],
            [DATE(2024, 2, 29), None, None],
            2,
        ),
    ],
)
def test_text_is_read_as_a_date_with_a_format(
    tmp_path: Path, text: str, values: list[Any], want: list[Any], failed: int
) -> None:
    outcome = evaluate(tmp_path, text, {"s": ("text", values)})
    assert outcome.values == want
    assert outcome.warnings == ({"invalid_conversion": failed} if failed else {})


UTC = dt.UTC


@pytest.mark.req("FR-EXPR-004")
def test_todatetime_reads_text_in_a_zone_and_gives_the_instant(tmp_path: Path) -> None:
    columns: Columns = {
        "s": (
            "text",
            [
                "2024-03-31 02:30:00",
                "2024-07-01 12:00:00",
                "2024-10-27 02:30:00",
                "x",
                "2024-07-01 12:00:00",
                None,
            ],
        ),
        "z": (
            "text",
            ["Europe/Paris", "Europe/Paris", "Europe/Paris", "Europe/Paris", "Nope/Zone", "UTC"],
        ),
    }
    outcome = evaluate(tmp_path, 'TODATETIME([s], "yyyy-mm-dd hh:mm:ss", [z])', columns)
    # The hour that does not exist is read with the offset in force before the change (UTC+1),
    # the hour that happens twice is its first occurrence (UTC+2).
    assert outcome.values == [
        dt.datetime(2024, 3, 31, 1, 30, tzinfo=UTC),
        dt.datetime(2024, 7, 1, 10, 0, tzinfo=UTC),
        dt.datetime(2024, 10, 27, 0, 30, tzinfo=UTC),
        None,
        None,
        None,
    ]
    assert outcome.warnings == {"invalid_conversion": 1, "domain": 1}
    assert evaluate(
        tmp_path, 'TODATETIME([s], "yyyy-mm-dd hh:mm:ss")', {"s": ("text", ["2024-07-01 12:00:00"])}
    ).values == [dt.datetime(2024, 7, 1, 12, 0, tzinfo=UTC)]


# --- Instants and zones ------------------------------------------------------------------------

ZONES = [
    "Europe/Paris",
    "America/New_York",
    "Asia/Kolkata",
    "Australia/Lord_Howe",
    "Pacific/Chatham",
    "America/St_Johns",
    "UTC",
    "Asia/Dubai",
    "Europe/London",
    "Asia/Tokyo",
]
# Hours around the changes of 2024 (the skipped hour, the repeated hour) and ordinary hours.
CHANGES = [
    dt.datetime(2024, 3, 31, 0, 0),
    dt.datetime(2024, 3, 31, 1, 0),
    dt.datetime(2024, 3, 31, 1, 30),
    dt.datetime(2024, 3, 31, 2, 30),
    dt.datetime(2024, 3, 31, 3, 0),
    dt.datetime(2024, 10, 27, 0, 30),
    dt.datetime(2024, 10, 27, 1, 30),
    dt.datetime(2024, 10, 27, 2, 30),
    dt.datetime(2024, 10, 27, 3, 0),
    dt.datetime(2024, 3, 10, 1, 30),
    dt.datetime(2024, 3, 10, 2, 30),
    dt.datetime(2024, 3, 10, 3, 30),
    dt.datetime(2024, 11, 3, 0, 59),
    dt.datetime(2024, 11, 3, 1, 30),
    dt.datetime(2024, 11, 3, 2, 0),
    dt.datetime(2024, 4, 7, 1, 45),
    dt.datetime(2024, 4, 7, 2, 15),
    dt.datetime(2024, 10, 6, 1, 45),
    dt.datetime(2024, 10, 6, 2, 15),
    dt.datetime(2024, 9, 29, 2, 45),
    dt.datetime(2024, 4, 7, 2, 45),
    dt.datetime(2024, 1, 15, 12, 0),
    dt.datetime(2024, 7, 15, 12, 0),
    dt.datetime(2024, 2, 29, 23, 59, 59),
    dt.datetime(1999, 12, 31, 23, 59),
    dt.datetime(2038, 1, 19, 3, 14, 8),
    dt.datetime(2030, 6, 1, 0, 0),
]


def zone_rows() -> list[dict[str, Any]]:
    rows = []
    for index, wall in enumerate(CHANGES):
        for step, zone in enumerate(ZONES):
            other = ZONES[(index + step * 3 + 1) % len(ZONES)]
            rows.append({"x": wall.replace(tzinfo=UTC), "f": zone, "t": other})
    rows.append({"x": None, "f": "UTC", "t": "UTC"})
    rows.append({"x": CHANGES[0].replace(tzinfo=UTC), "f": "Nope/Zone", "t": "UTC"})
    rows.append({"x": CHANGES[0].replace(tzinfo=UTC), "f": "UTC", "t": "europe/paris"})
    rows.append({"x": CHANGES[0].replace(tzinfo=UTC), "f": None, "t": "UTC"})
    return rows


@pytest.mark.req("FR-EXPR-004")
def test_converttz_across_the_changes_of_daylight_saving_time(tmp_path: Path) -> None:
    rows = zone_rows()
    columns: Columns = {
        "x": ("datetime", [r["x"] for r in rows]),
        "f": ("text", [r["f"] for r in rows]),
        "t": ("text", [r["t"] for r in rows]),
    }
    values, failures = expected(rows, lambda r: o.converttz(r["x"], r["f"], r["t"]))
    outcome = evaluate(tmp_path, "CONVERTTZ([x], [f], [t])", columns)
    assert len(outcome.values) == len(values)
    for row, (got, want) in enumerate(zip(outcome.values, values, strict=True)):
        assert got == want, f"row {row} {rows[row]}: got {got!r}, expected {want!r}"
    assert outcome.warnings == failures
    assert failures == {"domain": 3}


@pytest.mark.req("FR-EXPR-004")
@pytest.mark.parametrize(
    ("wall", "from_zone", "to_zone", "want"),
    [
        # Paris goes forward at 02:00 on 31 March 2024: 02:30 does not exist and is read as
        # 02:30 at UTC+1, that is 01:30 UTC, which is 03:30 in Paris.
        ("2024-03-31 02:30:00", "Europe/Paris", "Europe/Paris", "2024-03-31 03:30:00"),
        ("2024-03-31 01:59:00", "Europe/Paris", "UTC", "2024-03-31 00:59:00"),
        ("2024-03-31 03:00:00", "Europe/Paris", "UTC", "2024-03-31 01:00:00"),
        # Paris goes back at 03:00 on 27 October 2024: 02:30 happens twice, the first is UTC+2.
        ("2024-10-27 02:30:00", "Europe/Paris", "UTC", "2024-10-27 00:30:00"),
        ("2024-10-27 03:00:00", "Europe/Paris", "UTC", "2024-10-27 02:00:00"),
        ("2024-07-01 12:00:00", "Europe/Paris", "America/New_York", "2024-07-01 06:00:00"),
        ("2024-01-01 12:00:00", "Europe/Paris", "America/New_York", "2024-01-01 06:00:00"),
        ("2024-03-10 12:00:00", "America/New_York", "Europe/Paris", "2024-03-10 17:00:00"),
        ("2024-03-31 12:00:00", "America/New_York", "Europe/Paris", "2024-03-31 18:00:00"),
        ("2024-07-01 00:00:00", "Asia/Kolkata", "UTC", "2024-06-30 18:30:00"),
    ],
)
def test_converttz_gives_the_correct_local_time(
    tmp_path: Path, wall: str, from_zone: str, to_zone: str, want: str
) -> None:
    columns: Columns = {"x": ("datetime", [dt.datetime.fromisoformat(wall).replace(tzinfo=UTC)])}
    outcome = evaluate(tmp_path, f'CONVERTTZ([x], "{from_zone}", "{to_zone}")', columns)
    assert outcome.values == [dt.datetime.fromisoformat(want).replace(tzinfo=UTC)]
    assert outcome.warnings == {}


@pytest.mark.req("FR-EXPR-004")
def test_every_zone_of_the_allow_list_is_known_to_the_engine_and_to_the_oracle() -> None:
    from datalab_query.sqlgen import zones

    engine = duckdb.connect(":memory:")
    known = {row[0] for row in engine.execute("SELECT name FROM pg_timezone_names()").fetchall()}
    assert "Europe/Paris" in zones.ZONES
    assert "Nope/Zone" not in zones.ZONES
    assert len(zones.ZONES) > 300
    for name in zones.ZONES:
        assert name in known, name
        assert o.zone_ok(name), name


@pytest.mark.req("FR-EXPR-004")
def test_the_result_does_not_depend_on_the_time_zone_of_the_session(tmp_path: Path) -> None:
    rows = zone_rows()[:60]
    columns: Columns = {
        "x": ("datetime", [r["x"] for r in rows]),
        "f": ("text", [r["f"] for r in rows]),
        "t": ("text", [r["t"] for r in rows]),
    }
    results = []
    for session_zone in ("UTC", "Asia/Tokyo", "America/Los_Angeles"):
        engine = duckdb.connect(":memory:", config={"threads": 1})
        engine.execute("SET TimeZone = ?", [session_zone])
        for text in (
            "CONVERTTZ([x], [f], [t])",
            "HOUR([x])",
            'DATETRUNC([x], "day")',
            "YEAR([x]) * 1000 + DAY([x])",
        ):
            results.append((text, evaluate(tmp_path, text, columns, connection=engine).values))
    texts = {text for text, _ in results}
    for text in texts:
        runs = [values for name, values in results if name == text]
        assert all(run == runs[0] for run in runs), text


@pytest.mark.req("FR-EXPR-004")
def test_the_parts_and_cuts_of_a_datetime_are_those_of_utc(tmp_path: Path) -> None:
    stamps = [
        dt.datetime(2024, 2, 29, 23, 59, 59, tzinfo=UTC),
        dt.datetime(2024, 12, 31, 0, 0, 1, tzinfo=UTC),
        dt.datetime(2023, 3, 5, 13, 7, 9, tzinfo=UTC),
        None,
    ]
    columns: Columns = {"x": ("datetime", stamps)}
    assert evaluate(tmp_path, "YEAR([x])", columns).values == [2024, 2024, 2023, None]
    assert evaluate(tmp_path, "HOUR([x])", columns).values == [23, 0, 13, None]
    assert evaluate(tmp_path, "MINUTE([x])", columns).values == [59, 0, 7, None]
    assert evaluate(tmp_path, "SECOND([x])", columns).values == [59, 1, 9, None]
    assert evaluate(tmp_path, "WEEKDAY([x], 2)", columns).values == [4, 2, 7, None]
    for unit in ("year", "quarter", "month", "week", "day", "hour", "minute", "second"):
        values = evaluate(tmp_path, f'DATETRUNC([x], "{unit}")', columns).values
        assert values == [o.datetrunc(s, unit) for s in stamps], unit
    for unit, step in (
        ("hour", 30),
        ("minute", -90),
        ("second", 3601),
        ("day", 1),
        ("month", 1),
        ("year", -1),
        ("week", 2),
        ("quarter", 1),
    ):
        values = evaluate(tmp_path, f'DATEADD([x], {step}, "{unit}")', columns).values
        assert values == [o.dateadd(s, step, unit) for s in stamps], unit


# --- The volatile functions --------------------------------------------------------------------

NOW = dt.datetime(2024, 3, 31, 22, 30, 15, 123456, tzinfo=UTC)


@pytest.mark.req("FR-EXPR-004")
def test_today_and_now_are_the_instant_given_to_the_query_for_every_row(tmp_path: Path) -> None:
    columns: Columns = {"i": ("integer", list(range(5000)))}
    source = write_table(tmp_path, columns)
    today = evaluate(tmp_path, "TODAY()", columns, source=source, now=NOW)
    assert set(today.values) == {DATE(2024, 3, 31)}
    assert today.type == "date"
    now = evaluate(tmp_path, "NOW()", columns, source=source, now=NOW)
    assert set(now.values) == {NOW}
    assert now.type == "datetime"
    later = NOW + dt.timedelta(hours=2)
    assert set(evaluate(tmp_path, "TODAY()", columns, source=source, now=later).values) == {
        DATE(2024, 4, 1)
    }
    assert set(evaluate(tmp_path, "NOW()", columns, source=source, now=later).values) == {later}
    mixed = evaluate(
        tmp_path, 'DATEDIF(TODAY(), TODAY(), "D") + DAY(NOW())', columns, source=source, now=NOW
    )
    assert set(mixed.values) == {31}


@pytest.mark.req("FR-EXPR-004")
def test_the_generated_query_never_reads_the_clock(tmp_path: Path) -> None:
    from datalab_query.sqlgen.relation import build_checked

    columns: Columns = {"i": ("integer", [1, 2])}
    source = write_table(tmp_path, columns)
    plan, _ = compile_plan("YEAR(NOW()) + DAY(TODAY()) + HOUR(NOW())", columns)
    engine = duckdb.connect(":memory:", config={"threads": 1})
    from datalab_query.planner.plan import Project, ProjectItem, Scan

    node = Project(input=Scan(source=source), items=(ProjectItem(expression=plan, alias="result"),))
    built = build_checked(engine, node, tmp_path, now=NOW)
    sql = built.relation.sql_query().lower()
    for word in ("now()", "current_date", "current_timestamp", "today()", "get_current", "random"):
        assert word not in sql, word


@pytest.mark.req("FR-EXPR-004")
def test_a_query_without_a_clock_refuses_today_and_now(tmp_path: Path) -> None:
    columns: Columns = {"i": ("integer", [1])}
    source = write_table(tmp_path, columns)
    plan, _ = compile_plan("TODAY()", columns)
    with pytest.raises(ValidationFailedError):
        run_plan(tmp_path, source, plan)
    with pytest.raises(ValidationFailedError):
        run_plan(tmp_path, source, compile_plan("NOW()", columns)[0])
    with pytest.raises(ValidationFailedError):
        run_plan(tmp_path, source, plan, now=dt.datetime(2024, 1, 1))  # not an instant


@pytest.mark.req("FR-EXPR-004")
def test_the_clock_given_is_one_instant_whatever_its_zone(tmp_path: Path) -> None:
    columns: Columns = {"i": ("integer", [1])}
    paris = dt.datetime(2024, 4, 1, 0, 30, tzinfo=dt.timezone(dt.timedelta(hours=2)))
    assert evaluate(tmp_path, "TODAY()", columns, now=paris).values == [DATE(2024, 3, 31)]
    assert evaluate(tmp_path, "NOW()", columns, now=paris).values == [paris]
