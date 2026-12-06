# SPDX-License-Identifier: AGPL-3.0-or-later
"""Properties of the text, date and time functions (FR-EXPR-004, WP-M2-07): identities that hold
whatever the values are, checked over generated values with a fixed seed. They are not the
oracle tests: no expected value is computed here, only the relations between functions."""

import datetime as dt
import random
from pathlib import Path

import pytest

from .exprkit import Columns, evaluate

ALPHABET = "abcXYZ 09-é😀日́\n,'"
UTC = dt.UTC


def words(rng: random.Random, count: int) -> list[str]:
    return ["".join(rng.choice(ALPHABET) for _ in range(rng.randint(0, 12))) for _ in range(count)]


def days(rng: random.Random, count: int) -> list[dt.date]:
    start = dt.date(1990, 1, 1).toordinal()
    return [dt.date.fromordinal(rng.randint(start, start + 365 * 80)) for _ in range(count)]


@pytest.mark.req("FR-EXPR-004")
def test_the_text_functions_obey_their_identities(tmp_path: Path) -> None:
    rng = random.Random(7)  # noqa: S311 - a fixed seed, not a secret
    texts, others = words(rng, 300), words(rng, 300)
    columns: Columns = {
        "a": ("text", texts),
        "b": ("text", others),
        "n": ("integer", [rng.randint(0, 14) for _ in texts]),
    }
    every = [True] * 300

    def ok(expression: str) -> list[object]:
        outcome = evaluate(tmp_path, expression, columns)
        assert outcome.warnings == {}, expression
        return outcome.values

    # The length of a join is the sum of the lengths.
    assert ok("LEN(CONCAT([a], [b])) - LEN([a]) - LEN([b])") == [0] * 300
    # A text is its first n characters and the rest.
    assert ok("EXACT(LEFT([a], [n]) & MID([a], [n] + 1, LEN([a])), [a])") == every
    assert ok("LEN(RIGHT([a], LEN([a]))) - LEN([a])") == [0] * 300
    # The case functions are idempotent and keep the length.
    assert ok("EXACT(UPPER(UPPER([a])), UPPER([a]))") == every
    assert ok("EXACT(LOWER(UPPER(LOWER([a]))), LOWER([a]))") == every
    assert ok("LEN(UPPER([a])) - LEN([a])") == [0] * 300
    assert ok("LEN(PROPER([a])) - LEN([a])") == [0] * 300
    # Trimming twice is trimming once, and never grows a text.
    assert ok("EXACT(TRIM(TRIM([a])), TRIM([a]))") == every
    assert ok("LEN([a]) >= LEN(TRIM([a]))") == every
    # Replacing a text by itself changes nothing; replacing and replacing back is the identity
    # when the new text is not in the old one ("#" is not in the alphabet).
    assert ok("EXACT(SUBSTITUTE([a], [b], [b]), [a])") == every
    assert ok('EXACT(SUBSTITUTE(SUBSTITUTE([a], "a", "#"), "#", "a"), [a])') == every
    # What is found is where it is.
    found = evaluate(tmp_path, 'FIND("a", [a])', columns)
    assert found.values == [text.find("a") + 1 or None for text in texts]
    # An empty text has no place to start from (a domain failure); the others lack an "a".
    assert found.warnings == {
        "domain": sum(text == "" for text in texts),
        "not_available": sum(text != "" and "a" not in text for text in texts),
    }
    # Padding gives the length asked, or the text when it is longer.
    assert ok('LEN(PADLEFT([a], 8, "é😀")) - IF(LEN([a]) > 8, LEN([a]), 8)') == [0] * 300
    # The first part before a dash is the text before the first dash, or the whole text.
    assert ok('EXACT(SPLITPART([a], "-", 1), IFERROR(TEXTBEFORE([a], "-"), [a]))') == every
    # Two ways to count the digits 0 and 9 give the same number.
    digits = 'LEN(REGEXREPLACE([a], "[09]", ""))'
    assert ok(digits + ' - LEN(SUBSTITUTE(SUBSTITUTE([a], "0", ""), "9", ""))') == [0] * 300


@pytest.mark.req("FR-EXPR-004")
def test_the_date_functions_obey_their_identities(tmp_path: Path) -> None:
    rng = random.Random(11)  # noqa: S311 - a fixed seed, not a secret
    values = days(rng, 400)
    months = [rng.randint(-30, 30) for _ in values]
    columns: Columns = {"d": ("date", values), "m": ("integer", months)}
    every = [True] * 400

    def ok(expression: str) -> list[object]:
        outcome = evaluate(tmp_path, expression, columns)
        assert outcome.warnings == {}, expression
        return outcome.values

    # A date rebuilt from its parts, or read back from its text, is the date.
    assert ok("DATE(YEAR([d]), MONTH([d]), DAY([d])) = [d]") == every
    assert ok('TODATE(TEXT([d], "yyyy-mm-dd"), "yyyy-mm-dd") = [d]') == every
    assert ok('TODATE(TEXT([d], "d mmmm yyyy"), "d mmmm yyyy") = [d]') == every
    assert ok('TODATE(TEXT([d], "mmm dd, yyyy"), "mmm dd, yyyy") = [d]') == every
    # The last day of a month is in the same month, after the day, and is at least the 28th.
    assert ok("EOMONTH([d], 0) >= [d]") == every
    assert ok("MONTH(EOMONTH([d], 0)) = MONTH([d])") == every
    assert ok("DAY(EOMONTH([d], 0)) >= 28") == every
    # EDATE moves by the months asked, and DATEADD by months, quarters and years is EDATE.
    assert ok("EDATE(EDATE([d], 12), -12) <= [d]") == every
    assert ok('DATEADD([d], [m], "month") = EDATE([d], [m])') == every
    assert ok('DATEADD([d], [m], "year") = EDATE([d], [m] * 12)') == every
    assert ok('DATEADD([d], [m], "quarter") = EDATE([d], [m] * 3)') == every
    # From a day (not past the 28th) to the same day k months on, there are k complete months.
    ahead = [abs(m) for m in months]
    early: Columns = {
        "d": ("date", [x.replace(day=min(x.day, 28)) for x in values]),
        "k": ("integer", ahead),
    }
    complete = evaluate(tmp_path, 'DATEDIF([d], EDATE([d], [k]), "M") - [k]', early)
    assert complete.values == [0] * 400
    # The week of type 21 is the ISO week; the weekdays of types 1 and 2 are a day apart.
    assert ok("WEEKNUM([d], 21) - ISOWEEKNUM([d])") == [0] * 400
    assert ok("MOD(WEEKDAY([d], 2) - WEEKDAY([d], 1), 7)") == [6] * 400
    # A cut date is cut, never after the date, and is its own cut.
    assert ok('DATETRUNC([d], "month") <= [d]') == every
    assert ok('DATETRUNC(DATETRUNC([d], "month"), "month") = DATETRUNC([d], "month")') == every
    assert ok('DAY(DATETRUNC([d], "month"))') == [1] * 400
    assert ok('WEEKDAY(DATETRUNC([d], "week"), 2)') == [1] * 400
    # Working days: a day and the 7 working days after it are 8 working days when the first is
    # one, and 7 when it is a Saturday or a Sunday.
    assert ok("NETWORKDAYS([d], WORKDAY([d], 7))") == [8 if d.weekday() < 5 else 7 for d in values]
    assert ok("NETWORKDAYS([d], [d])") == [1 if d.weekday() < 5 else 0 for d in values]
    # YEARFRAC does not depend on the order of the dates.
    assert ok("YEARFRAC([d], EDATE([d], 12), 3) - YEARFRAC(EDATE([d], 12), [d], 3)") == [0.0] * 400


@pytest.mark.req("FR-EXPR-004")
def test_converttz_goes_back_where_it_came_from_outside_the_changes(tmp_path: Path) -> None:
    rng = random.Random(13)  # noqa: S311 - a fixed seed, not a secret
    zones = ["Europe/Paris", "America/New_York", "Asia/Tokyo", "Australia/Sydney", "UTC"]
    # Mid-summer and mid-winter midday: far from every change of the zones above.
    instants = [
        dt.datetime(
            rng.randint(1995, 2035),
            rng.choice([1, 7]),
            rng.randint(5, 20),
            rng.randint(9, 15),
            rng.randint(0, 59),
            tzinfo=UTC,
        )
        for _ in range(300)
    ]
    columns: Columns = {
        "x": ("datetime", instants),
        "a": ("text", [rng.choice(zones) for _ in instants]),
        "b": ("text", [rng.choice(zones) for _ in instants]),
    }
    back = evaluate(tmp_path, "CONVERTTZ(CONVERTTZ([x], [a], [b]), [b], [a]) = [x]", columns)
    assert back.warnings == {}
    assert back.values == [True] * 300
    # An instant that stays in its zone is not moved.
    assert evaluate(tmp_path, "CONVERTTZ([x], [a], [a]) = [x]", columns).values == [True] * 300
