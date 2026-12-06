# SPDX-License-Identifier: AGPL-3.0-or-later
"""`TEXT` with a format, in the English form: numbers and dates (expression-language.md, "Formats
of TEXT"; FR-EXPR-004, WP-M2-07 acceptance criterion 1). The expected text of each case is written
out from the rule of the format, not read from a parser."""

import datetime as dt
import decimal
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from . import exproracle_dates as o
from .exprkit import Columns, evaluate
from .exproracle import FailError as Fail
from .exproracle import expected

D = decimal.Decimal
UTC = dt.UTC


def number_text(
    value: Any,
    *,
    digits: int = 1,
    grouping: bool = False,
    decimals: int = 0,
    percent: bool = False,
    prefix: str = "",
    suffix: str = "",
) -> str | None:
    if value is None:
        return None
    exact = D(format(value, ".14e")) if isinstance(value, float) else D(value)
    if percent:
        exact *= 100
    if abs(exact) >= D(10) ** 15:
        raise Fail("overflow")
    rounded = exact.quantize(
        D(1).scaleb(-decimals), rounding=decimal.ROUND_HALF_UP, context=decimal.Context(prec=80)
    )
    whole, _, fraction = format(abs(rounded), "f").partition(".")
    whole = whole.zfill(digits)
    if grouping:
        whole = (
            format(int(whole), ",").rjust(len(whole), "0")
            if digits > 1
            else format(int(whole), ",")
        )
    text = whole + ("." + fraction if decimals else "")
    return ("-" if rounded < 0 else "") + prefix + text + ("%" if percent else "") + suffix


VALUES: Columns = {
    "x": (
        "number",
        [
            0.0,
            1.5,
            -1.5,
            1234567.891,
            -1234567.891,
            0.005,
            2.675,
            1e14,
            0.4,
            -0.4,
            None,
            1e15,
            0.999,
            1.005,
        ],
    ),
    "i": ("integer", [0, 1, -1, 1234567, -1234567, 5, 12, -3, 999, 1000, None, 10**15, 7, 100]),
    "d": (
        "decimal",
        [
            D("0.000"),
            D("1.005"),
            D("-1.005"),
            D("1234.568"),
            D("-0.500"),
            D("0.004"),
            D("2.675"),
            D("99999.999"),
            D("0.500"),
            D("-0.400"),
            None,
            D("-2.675"),
            D("0.995"),
            D("12.000"),
        ],
    ),
}
ROWS = [
    {"x": x, "i": i, "d": d}
    for x, i, d in zip(VALUES["x"][1], VALUES["i"][1], VALUES["d"][1], strict=True)
]
NUMBER_FORMATS: list[tuple[str, dict[str, Any]]] = [
    ("0", {}),
    ("00000", {"digits": 5}),
    ("0.0", {"decimals": 1}),
    ("0.00", {"decimals": 2}),
    ("#,##0", {"grouping": True}),
    ("#,##0.00", {"grouping": True, "decimals": 2}),
    ("0%", {"percent": True}),
    ("0.0%", {"percent": True, "decimals": 1}),
    ('"EUR "#,##0.00', {"prefix": "EUR ", "grouping": True, "decimals": 2}),
    ("$#,##0.00", {"prefix": "$", "grouping": True, "decimals": 2}),
    ('0" units"', {"suffix": " units"}),
    ("(0.0)", {"prefix": "(", "suffix": ")", "decimals": 1}),
    ("0.000000", {"decimals": 6}),
]


@pytest.mark.req("FR-EXPR-004")
@pytest.mark.parametrize("column", ["x", "i", "d"])
@pytest.mark.parametrize(("pattern", "options"), NUMBER_FORMATS, ids=[f[0] for f in NUMBER_FORMATS])
def test_text_formats_numbers_as_the_oracle_does(
    tmp_path: Path, column: str, pattern: str, options: dict[str, Any]
) -> None:
    quoted = pattern.replace('"', '""')
    values, failures = expected(ROWS, lambda r: number_text(r[column], **options))
    outcome = evaluate(tmp_path, f'TEXT([{column}], "{quoted}")', VALUES)
    assert outcome.values == values
    assert outcome.warnings == failures


DATES: list[dt.date | None] = [
    dt.date(2024, 2, 29),
    dt.date(2023, 12, 31),
    dt.date(1999, 1, 5),
    dt.date(999, 7, 4),
    dt.date(2000, 10, 9),
    None,
    dt.date(9999, 12, 31),
    dt.date(2024, 11, 3),
]
STAMPS: list[dt.datetime | None] = [
    dt.datetime(2024, 2, 29, 13, 5, 9, tzinfo=UTC),
    dt.datetime(2023, 12, 31, 0, 0, 0, tzinfo=UTC),
    dt.datetime(1999, 1, 5, 12, 0, 1, tzinfo=UTC),
    dt.datetime(2000, 10, 9, 23, 59, 59, tzinfo=UTC),
    None,
    dt.datetime(2024, 11, 3, 9, 7, 0, tzinfo=UTC),
    dt.datetime(2024, 3, 3, 0, 30, 0, tzinfo=UTC),
    dt.datetime(2024, 3, 3, 11, 59, 59, tzinfo=UTC),
]
TIMES: list[dt.time | None] = [
    dt.time(13, 5, 9),
    dt.time(0, 0, 0),
    dt.time(12, 0, 1),
    dt.time(23, 59, 59),
    None,
    dt.time(9, 7, 0),
    dt.time(0, 30, 0),
    dt.time(11, 59, 59),
]
TEMPORAL: Columns = {
    "d": ("date", DATES),
    "x": ("datetime", STAMPS),
    "t": ("time", TIMES),
}


def clock12(hour: int) -> int:
    return hour % 12 or 12


DATE_FORMATS: list[tuple[str, str, Callable[[Any], str]]] = [
    ("d", "yyyy-mm-dd", lambda v: f"{v.year:04d}-{v.month:02d}-{v.day:02d}"),
    ("d", "d/m/yy", lambda v: f"{v.day}/{v.month}/{v.year % 100:02d}"),
    ("d", "dd.mm.yyyy", lambda v: f"{v.day:02d}.{v.month:02d}.{v.year:04d}"),
    (
        "d",
        "dddd d mmmm yyyy",
        lambda v: f"{o.DAYS[v.weekday()]} {v.day} {o.MONTHS[v.month - 1]} {v.year:04d}",
    ),
    (
        "d",
        "ddd, mmm dd",
        lambda v: f"{o.DAYS[v.weekday()][:3]}, {o.MONTHS[v.month - 1][:3]} {v.day:02d}",
    ),
    ("d", 'yyyy"Q"', lambda v: f"{v.year:04d}Q"),
    ("d", "yyyy\\-mm", lambda v: f"{v.year:04d}-{v.month:02d}"),
    ("d", "hh:mm:ss", lambda v: "00:00:00"),
    (
        "x",
        "yyyy-mm-dd hh:mm:ss",
        lambda v: (
            f"{v.year:04d}-{v.month:02d}-{v.day:02d} {v.hour:02d}:{v.minute:02d}:{v.second:02d}"
        ),
    ),
    (
        "x",
        'yyyy-mm-dd"T"hh:mm',
        lambda v: f"{v.year:04d}-{v.month:02d}-{v.day:02d}T{v.hour:02d}:{v.minute:02d}",
    ),
    (
        "x",
        "h:mm AM/PM",
        lambda v: f"{clock12(v.hour)}:{v.minute:02d} {'AM' if v.hour < 12 else 'PM'}",
    ),
    (
        "x",
        "hh:mm:ss AM/PM",
        lambda v: (
            f"{clock12(v.hour):02d}:{v.minute:02d}:{v.second:02d} {'AM' if v.hour < 12 else 'PM'}"
        ),
    ),
    ("x", "mm/dd mm:ss", lambda v: f"{v.month:02d}/{v.day:02d} {v.minute:02d}:{v.second:02d}"),
    ("x", "m h:m:s", lambda v: f"{v.month} {v.hour}:{v.minute}:{v.second}"),
    ("t", "hh:mm:ss", lambda v: f"{v.hour:02d}:{v.minute:02d}:{v.second:02d}"),
    ("t", "h:mm", lambda v: f"{v.hour}:{v.minute:02d}"),
    (
        "t",
        "h:mm AM/PM",
        lambda v: f"{clock12(v.hour)}:{v.minute:02d} {'AM' if v.hour < 12 else 'PM'}",
    ),
]


@pytest.mark.req("FR-EXPR-004")
@pytest.mark.parametrize(
    ("column", "pattern", "render"), DATE_FORMATS, ids=[f"{c}:{p}" for c, p, _ in DATE_FORMATS]
)
def test_text_formats_dates_times_and_instants_in_english(
    tmp_path: Path, column: str, pattern: str, render: Callable[[Any], str]
) -> None:
    quoted = pattern.replace('"', '""')
    outcome = evaluate(tmp_path, f'TEXT([{column}], "{quoted}")', TEMPORAL)
    values = TEMPORAL[column][1]
    assert outcome.values == [None if v is None else render(v) for v in values]
    assert outcome.warnings == {}


@pytest.mark.req("FR-EXPR-004")
def test_text_gives_the_year_of_a_date_before_1000_with_four_digits(tmp_path: Path) -> None:
    columns: Columns = {"d": ("date", [dt.date(1, 1, 1), dt.date(999, 12, 31)])}
    assert evaluate(tmp_path, 'TEXT([d], "yyyy")', columns).values == ["0001", "0999"]
