# SPDX-License-Identifier: AGPL-3.0-or-later
"""The expected values of the date and time functions, from the rules of expression-language.md
("Date and time", "Decided behaviours", "Date and time functions of the row context") and nothing
else: `datetime`, `calendar` and `zoneinfo` of the standard library. No SQL, no DuckDB, no code of
the generator (WP-M2-07).

A date is a real date (no serial number, no 1900 leap-year bug); the years go from 1 to 9999. A
datetime is an instant; its parts are those of UTC. A local time in a zone that does not exist
(the hour skipped when the clocks go forward) is read with the offset in force before the change,
and a local time that happens twice (when the clocks go back) is its first occurrence.
"""

import calendar
import datetime as dt
import decimal
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .exproracle import FailError as Fail

UTC = dt.UTC
MONTHS = (
    "January February March April May June July August September October November December"
).split()
DAYS = "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split()


def n(value: int | None) -> int:
    return 0 if value is None else value


def months_to(year: int, month: int, delta: int) -> tuple[int, int]:
    index = year * 12 + (month - 1) + delta
    new_year = index // 12
    if not 1 <= new_year <= 9999:
        raise Fail("overflow")
    return new_year, index % 12 + 1


def date_of(year: int | None, month: int | None, day: int | None) -> dt.date:
    new_year, new_month = months_to(0, 1, n(year) * 12 + n(month) - 1)
    try:
        return dt.date(new_year, new_month, 1) + dt.timedelta(days=n(day) - 1)
    except OverflowError:
        raise Fail("overflow") from None


def time_of(hour: int | None, minute: int | None, second: int | None) -> dt.time:
    total = n(hour) * 3600 + n(minute) * 60 + n(second)
    if total < 0:
        raise Fail("domain")
    total %= 86400
    return dt.time(total // 3600, total % 3600 // 60, total % 60)


def eomonth(day: dt.date | None, months: int | None) -> dt.date | None:
    if day is None:
        return None
    year, month = months_to(day.year, day.month, n(months))
    return dt.date(year, month, calendar.monthrange(year, month)[1])


def edate(day: dt.date | None, months: int | None) -> dt.date | None:
    if day is None:
        return None
    year, month = months_to(day.year, day.month, n(months))
    return dt.date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def datedif(start: dt.date | None, end: dt.date | None, unit: str | None) -> int | None:
    if start is None or end is None:
        return None
    if start > end:
        raise Fail("domain")
    code = (unit or "").upper()
    months = (end.year - start.year) * 12 + end.month - start.month - (end.day < start.day)
    if code == "Y":
        return months // 12
    if code == "M":
        return months
    if code == "D":
        return (end - start).days
    if code == "YM":
        return months % 12
    raise Fail("domain")


def weekday(day: dt.date | None, kind: int | None = 1) -> int | None:
    if day is None:
        return None
    if kind == 1:
        return (day.weekday() + 1) % 7 + 1
    if kind == 2:
        return day.weekday() + 1
    if kind == 3:
        return day.weekday()
    if kind is not None and 11 <= kind <= 17:
        return (day.weekday() - (kind - 11)) % 7 + 1
    raise Fail("domain")


def weeknum(day: dt.date | None, kind: int | None = 1) -> int | None:
    if day is None:
        return None
    if kind == 21:
        return day.isocalendar()[1]
    first_day = {1: 6, 2: 0}.get(kind or 0, (kind or 0) - 11 if 11 <= (kind or 0) <= 17 else -1)
    if first_day < 0:
        raise Fail("domain")
    # The week of January 1 is week 1; every later day that begins a week starts the next one.
    jan1 = dt.date(day.year, 1, 1)
    starts = sum(
        1
        for offset in range((day - jan1).days)
        if (jan1 + dt.timedelta(days=offset + 1)).weekday() == first_day
    )
    return 1 + starts


def isoweeknum(day: dt.date | None) -> int | None:
    return None if day is None else day.isocalendar()[1]


def networkdays(start: dt.date | None, end: dt.date | None) -> int | None:
    if start is None or end is None:
        return None
    low, high = min(start, end), max(start, end)
    count = sum(
        1
        for offset in range((high - low).days + 1)
        if (low + dt.timedelta(days=offset)).weekday() < 5
    )
    return count if start <= end else -count


def workday(start: dt.date | None, days: int | None) -> dt.date | None:
    if start is None:
        return None
    step, left, current = (1 if n(days) >= 0 else -1), abs(n(days)), start
    try:
        while left:
            current += dt.timedelta(days=step)
            if current.weekday() < 5:
                left -= 1
    except OverflowError:
        raise Fail("overflow") from None
    return current


def is_last_february(day: dt.date) -> bool:
    return day.month == 2 and day.day == calendar.monthrange(day.year, 2)[1]


def thirty_360(start: dt.date, end: dt.date, european: bool) -> float:
    d1, d2 = start.day, end.day
    if european:
        d1, d2 = min(d1, 30), min(d2, 30)
    else:
        if is_last_february(start) and is_last_february(end):
            d2 = 30
        if is_last_february(start):
            d1 = 30
        if d2 == 31 and d1 >= 30:
            d2 = 30
        if d1 == 31:
            d1 = 30
    return ((end.year - start.year) * 360 + (end.month - start.month) * 30 + d2 - d1) / 360


def actual_actual(start: dt.date, end: dt.date) -> float:
    days = (end - start).days
    within_a_year = end.year == start.year or (
        end.year == start.year + 1 and (start.month, start.day) >= (end.month, end.day)
    )
    if not within_a_year:
        years = range(start.year, end.year + 1)
        return days / (sum(366 if calendar.isleap(y) else 365 for y in years) / len(years))
    if start.year == end.year:
        return days / (366 if calendar.isleap(start.year) else 365)
    feb29s = [dt.date(y, 2, 29) for y in (start.year, end.year) if calendar.isleap(y)]
    return days / (366 if any(start <= f <= end for f in feb29s) else 365)


def yearfrac(start: dt.date | None, end: dt.date | None, basis: int | None = 0) -> float | None:
    if start is None or end is None:
        return None
    if basis not in (0, 1, 2, 3, 4) and basis is not None:
        raise Fail("domain")
    start, end = min(start, end), max(start, end)
    days = (end - start).days
    return {
        0: lambda: thirty_360(start, end, european=False),
        1: lambda: actual_actual(start, end),
        2: lambda: days / 360,
        3: lambda: days / 365,
        4: lambda: thirty_360(start, end, european=True),
    }[n(basis)]()


def add_months(day: dt.date, months: int) -> dt.date:
    year, month = months_to(day.year, day.month, months)
    return dt.date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


DATE_UNITS = {
    "day": 1,
    "days": 1,
    "week": 7,
    "weeks": 7,
    "month": 0,
    "months": 0,
    "quarter": 0,
    "quarters": 0,
    "year": 0,
    "years": 0,
}
CLOCK_UNITS = {"hour": 3600, "hours": 3600, "minute": 60, "minutes": 60, "second": 1, "seconds": 1}
MONTH_STEPS = {"month": 1, "months": 1, "quarter": 3, "quarters": 3, "year": 12, "years": 12}


def dateadd(value: dt.date | dt.datetime | None, count: int | None, unit: str | None) -> Any:
    if value is None:
        return None
    word = (unit or "").lower()
    amount = n(count)
    try:
        if isinstance(value, dt.datetime):
            if word in CLOCK_UNITS:
                return value + dt.timedelta(seconds=amount * CLOCK_UNITS[word])
            if DATE_UNITS.get(word):
                return value + dt.timedelta(days=amount * DATE_UNITS[word])
            if word in MONTH_STEPS:
                moved = add_months(value.date(), amount * MONTH_STEPS[word])
                return dt.datetime.combine(moved, value.timetz())
            raise Fail("domain")
        if DATE_UNITS.get(word):
            return value + dt.timedelta(days=amount * DATE_UNITS[word])
        if word in MONTH_STEPS:
            return add_months(value, amount * MONTH_STEPS[word])
    except OverflowError:
        raise Fail("overflow") from None
    raise Fail("domain")


def datetrunc(value: dt.date | dt.datetime | None, unit: str | None) -> Any:
    if value is None:
        return None
    word = (unit or "").lower()
    day = value.date() if isinstance(value, dt.datetime) else value
    cuts: dict[str, dt.date] = {
        "year": dt.date(day.year, 1, 1),
        "quarter": dt.date(day.year, (day.month - 1) // 3 * 3 + 1, 1),
        "month": dt.date(day.year, day.month, 1),
        "week": day - dt.timedelta(days=day.weekday()),
        "day": day,
    }
    if word in cuts:
        if isinstance(value, dt.datetime):
            return dt.datetime.combine(cuts[word], dt.time(), tzinfo=UTC)
        return cuts[word]
    if isinstance(value, dt.datetime) and word in ("hour", "minute", "second"):
        keep = {"hour": 0, "minute": 1, "second": 2}[word]
        parts = [value.hour, value.minute, value.second]
        parts = [p if i <= keep else 0 for i, p in enumerate(parts)]
        return value.replace(hour=parts[0], minute=parts[1], second=parts[2], microsecond=0)
    raise Fail("domain")


def local_to_instant(wall: dt.datetime, zone: str) -> dt.datetime:
    """The first occurrence of a local time that happens twice, the offset before the change for
    one that does not exist."""
    return wall.replace(tzinfo=ZoneInfo(zone), fold=0).astimezone(UTC)


def zone_ok(zone: str | None) -> bool:
    try:
        return bool(zone) and zone not in ("localtime",) and ZoneInfo(zone or "") is not None
    except ZoneInfoNotFoundError, ValueError, OSError:
        return False


def converttz(value: dt.datetime | None, from_zone: str | None, to_zone: str | None) -> Any:
    """The wall clock of `value` (its fields in UTC) read in `from_zone`, shown in `to_zone`, and
    given again as a datetime whose fields are that local time."""
    if value is None:
        return None
    if not (zone_ok(from_zone) and zone_ok(to_zone)):
        raise Fail("domain")
    instant = local_to_instant(value.astimezone(UTC).replace(tzinfo=None), from_zone or "")
    local = instant.astimezone(ZoneInfo(to_zone or "")).replace(tzinfo=None)
    return local.replace(tzinfo=UTC)


def month_name(day: dt.date | None, short: bool | None = False) -> str | None:
    if day is None:
        return None
    name = MONTHS[day.month - 1]
    return name[:3] if short else name


def day_name(day: dt.date | None, short: bool | None = False) -> str | None:
    if day is None:
        return None
    name = DAYS[day.weekday()]
    return name[:3] if short else name


def number_text(value: decimal.Decimal) -> str:
    return format(value, "f")
