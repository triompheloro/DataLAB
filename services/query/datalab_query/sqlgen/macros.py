# SPDX-License-Identifier: AGPL-3.0-or-later
"""The engine macros the expression generator calls (WP-M2-06).

Each macro is a fixed text, written here and nowhere else: no value of a plan, a column name or a
caller ever becomes part of one. A macro is a name for a computation DuckDB has no function for:
`TRY` (an error becomes the empty value), the parse of a number from text, the decimal pre-step
of ROUND, the text of a number. Installed in the connection of a query before the first
expression is generated; installing them again changes nothing.
"""

import duckdb

# Text of a number: optional spaces, a sign, digits with an optional point, an optional exponent.
# No thousands separator, no "nan", no "inf", no underscore (DuckDB's own cast accepts those).
_NUMBER = r"[ ]*[+-]?([0-9]+([.][0-9]*)?|[.][0-9]+)([eE][+-]?[0-9]+)?[ ]*"
_INTEGER = r"[ ]*[+-]?[0-9]+[ ]*"
_DATE = r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
_STAMP = r"[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}(:[0-9]{2}([.][0-9]{1,6})?)?"
_ZONE = r"(Z|[+-][0-9]{2}:[0-9]{2})"


def install(connection: duckdb.DuckDBPyConnection) -> None:
    """Create the macros in the connection (temporary, so that nothing is written to disk)."""
    _install_numbers(connection)
    _install_text(connection)
    _install_dates(connection)


def _install_numbers(connection: duckdb.DuckDBPyConnection) -> None:
    connection.execute("CREATE OR REPLACE TEMP MACRO dl_try(x) AS TRY(x)")
    connection.execute(
        "CREATE OR REPLACE TEMP MACRO dl_text_number(t) AS "
        "CASE WHEN regexp_full_match(t, '" + _NUMBER + "') THEN TRY_CAST(trim(t) AS DOUBLE) END"
    )
    connection.execute(
        "CREATE OR REPLACE TEMP MACRO dl_text_integer(t) AS "
        "CASE WHEN regexp_full_match(t, '" + _INTEGER + "') THEN TRY_CAST(trim(t) AS BIGINT) END"
    )
    connection.execute(
        "CREATE OR REPLACE TEMP MACRO dl_text_date(t) AS "
        "CASE WHEN regexp_full_match(t, '" + _DATE + "') THEN list_transform("
        "[TRY_CAST(t AS DATE)], lambda r: CASE WHEN year(r) BETWEEN 1 AND 9999 THEN r END)[1] END"
    )
    connection.execute(
        "CREATE OR REPLACE TEMP MACRO dl_text_datetime(t) AS "
        "list_transform([CASE WHEN regexp_full_match(t, '" + _STAMP + "') "
        "THEN timezone('UTC', TRY_CAST(replace(t, 'T', ' ') AS TIMESTAMP)) "
        "WHEN regexp_full_match(t, '" + _STAMP + _ZONE + "') "
        "THEN TRY_CAST(replace(t, 'T', ' ') AS TIMESTAMPTZ) END], lambda r: CASE WHEN "
        "year(timezone('UTC', r)) BETWEEN 1 AND 9999 THEN r END)[1]"
    )
    # The text of a number with at most 15 significant digits, as Excel writes it.
    connection.execute(
        "CREATE OR REPLACE TEMP MACRO dl_number_text(x) AS "
        "CASE WHEN x = 0 THEN '0' ELSE upper(printf('%.15g', x)) END"
    )
    # NUMBERVALUE: the group separator is removed, the decimal separator is made a point, a
    # trailing % divides by 100 each time. A group separator after the decimal one, or the same
    # character for both, is not a number.
    connection.execute(
        "CREATE OR REPLACE TEMP MACRO dl_numbervalue(t, dsep, gsep) AS "
        "CASE WHEN length(dsep) = 0 OR dsep = gsep THEN NULL "
        "WHEN strpos(t, left(dsep, 1)) > 0 AND length(gsep) > 0 AND "
        "strpos(substr(t, strpos(t, left(dsep, 1))), left(gsep, 1)) > 0 THEN NULL "
        "ELSE list_transform([replace(replace(replace(replace(t, ' ', ''), left(gsep, 1), ''), "
        "left(dsep, 1), '.'), '%', '')], lambda b: "
        "CASE WHEN length(b) = 0 THEN 0.0 ELSE dl_text_number(b) END)[1] "
        "/ power(100.0, length(t) - length(replace(t, '%', ''))) END"
    )
    # The decimal pre-step of ROUND, ROUNDUP, ROUNDDOWN and TRUNC (decision 209): the value is
    # first limited to 15 significant digits, taken from its text, then rounded in decimal. The
    # 15 digits are `m`, an integer, times a power of ten `e`; `k` digits are dropped. Half away
    # from zero ('half'), away from zero ('up') or toward zero ('down'). The result is the double
    # nearest to the decimal result (a division of two exact numbers, or the text parsed back).
    connection.execute(
        "CREATE OR REPLACE TEMP MACRO dl_round_double(x, d, mode) AS "
        "CASE WHEN x IS NULL OR d IS NULL THEN NULL WHEN x = 0 THEN 0.0 ELSE "
        "CASE WHEN x < 0 THEN -1.0 ELSE 1.0 END * list_transform([printf('%.14e', abs(x))], "
        "lambda s: list_transform([-d - (CAST(substr(s, 18) AS BIGINT) - 14)], lambda k: "
        "CASE WHEN k <= 0 THEN CAST(s AS DOUBLE) ELSE "
        "list_transform([CASE WHEN k > 15 THEN CASE WHEN mode = 'up' THEN 1 ELSE 0 END ELSE "
        "list_transform([{'m': CAST(substr(s, 1, 1) || substr(s, 3, 14) AS BIGINT), "
        "'p': CAST(power(10, least(k, 15)) AS BIGINT)}], lambda mp: "
        "mp.m // mp.p + CASE mode WHEN 'half' THEN CASE WHEN 2 * (mp.m % mp.p) >= mp.p "
        "THEN 1 ELSE 0 END WHEN 'up' THEN CASE WHEN mp.m % mp.p > 0 THEN 1 ELSE 0 END "
        "ELSE 0 END)[1] END], lambda q: "
        "CASE WHEN d BETWEEN 0 AND 22 THEN q / power(10.0, d) "
        "WHEN d BETWEEN -22 AND -1 THEN q * power(10.0, -d) "
        "ELSE TRY_CAST(CAST(q AS VARCHAR) || 'e' || CAST(-d AS VARCHAR) AS DOUBLE) END)[1] "
        "END)[1])[1] "
        "END"
    )


# --- Text (WP-M2-07) ---------------------------------------------------------------------------
# A character is a code point: the cuts go through the list of the characters of the text
# (`string_split(t, '')`), not through `left`, `right` or `substring`, which count clusters.

_POWERS = (
    "CAST(1 AS HUGEINT), CAST(10 AS HUGEINT), CAST(100 AS HUGEINT), CAST(1000 AS HUGEINT), "
    "CAST(10000 AS HUGEINT), CAST(100000 AS HUGEINT), CAST(1000000 AS HUGEINT), CAST(10000000 "
    "AS HUGEINT), CAST(100000000 AS HUGEINT), CAST(1000000000 AS HUGEINT), CAST(10000000000 "
    "AS HUGEINT), CAST(100000000000 AS HUGEINT), CAST(1000000000000 AS HUGEINT), "
    "CAST(10000000000000 AS HUGEINT), CAST(100000000000000 AS HUGEINT), CAST(1000000000000000 "
    "AS HUGEINT), CAST(10000000000000000 AS HUGEINT), CAST(100000000000000000 AS HUGEINT), "
    "CAST(1000000000000000000 AS HUGEINT), CAST(10000000000000000000 AS HUGEINT), "
    "CAST(100000000000000000000 AS HUGEINT), CAST(1000000000000000000000 AS HUGEINT), "
    "CAST(10000000000000000000000 AS HUGEINT), CAST(100000000000000000000000 AS HUGEINT), "
    "CAST(1000000000000000000000000 AS HUGEINT), CAST(10000000000000000000000000 AS HUGEINT), "
    "CAST(100000000000000000000000000 AS HUGEINT), CAST(1000000000000000000000000000 AS "
    "HUGEINT), CAST(10000000000000000000000000000 AS HUGEINT), "
    "CAST(100000000000000000000000000000 AS HUGEINT), CAST(1000000000000000000000000000000 AS "
    "HUGEINT), CAST(10000000000000000000000000000000 AS HUGEINT), "
    "CAST(100000000000000000000000000000000 AS HUGEINT), "
    "CAST(1000000000000000000000000000000000 AS HUGEINT), "
    "CAST(10000000000000000000000000000000000 AS HUGEINT), "
    "CAST(100000000000000000000000000000000000 AS HUGEINT), "
    "CAST(1000000000000000000000000000000000000 AS HUGEINT), "
    "CAST(10000000000000000000000000000000000000 AS HUGEINT), "
    "CAST(100000000000000000000000000000000000000 AS HUGEINT) "
)
_ESCAPE = r"'([\\.+*?()|\[\]{}^$])', '\\\1', 'g'"
_MACROS_TEXT = (
    "CREATE OR REPLACE TEMP MACRO "
    "dl_pow10(k) AS list_extract([" + _POWERS + "], k + 1)" + ";\n"
    "CREATE OR REPLACE TEMP MACRO "
    "dl_left(t, n) AS array_to_string(list_slice(string_split(t, ''), 1, n), '')" + ";\n"
    "CREATE OR REPLACE TEMP MACRO "
    "dl_mid(t, s, n) AS array_to_string(list_slice(string_split(t, ''), s, "
    "CAST(least(CAST(s AS HUGEINT) + n - 1, 1000000000) AS BIGINT)), '')" + ";\n"
    "CREATE OR REPLACE TEMP MACRO "
    "dl_tail(t, s) AS array_to_string(list_slice(string_split(t, ''), s, 1000000000), '')" + ";\n"
    "CREATE OR REPLACE TEMP MACRO "
    "dl_right(t, n) AS array_to_string(list_slice(string_split(t, ''), "
    "CAST(greatest(CAST(length(t) AS HUGEINT) - n + 1, 1) AS BIGINT), length(t)), '')" + ";\n"
    # The first letter of each word in capitals, the others in small letters; a word starts after
    # any character that is not a letter.
    "CREATE OR REPLACE TEMP MACRO "
    "dl_proper(t) AS list_transform([string_split(t, '')], lambda l: array_to_string("
    "list_transform(l, lambda c, i: CASE WHEN i > 1 AND regexp_matches(l[i - 1], '^[\\pL\\pM]$') "
    "THEN lower(c) ELSE upper(c) END), ''))[1]" + ";\n"
    "CREATE OR REPLACE TEMP MACRO "
    "dl_trim(t) AS regexp_replace(regexp_replace(t, ' +', ' ', 'g'), '^ | $', '', 'g')" + ";\n"
    "CREATE OR REPLACE TEMP MACRO "
    "dl_clean(t) AS regexp_replace(t, '[\\x00-\\x1f]', '', 'g')" + ";\n"
    # The `k`-th occurrence of `o` replaced by `w` (all of them when `k` is empty).
    "CREATE OR REPLACE TEMP MACRO "
    "dl_join(l, d) AS CASE WHEN len(l) = 0 THEN '' ELSE list_reduce(l, lambda a, b: a || d || b) "
    "END" + ";\n"
    "CREATE OR REPLACE TEMP MACRO "
    "dl_zeros(s, n) AS CASE WHEN length(s) >= n THEN s ELSE lpad(s, n, '0') END" + ";\n"
    "CREATE OR REPLACE TEMP MACRO "
    "dl_substitute(t, o, w, k) AS CASE WHEN o = '' THEN t WHEN k IS NULL THEN replace(t, o, w) "
    "ELSE list_transform([string_split(t, o)], lambda p: CASE WHEN len(p) - 1 < k THEN t ELSE "
    "dl_join(list_slice(p, 1, k), o) || w || dl_join(list_slice(p, k + 1, len(p)), o) END)[1] "
    "END" + ";\n"
    # The regular expression of a search with the wildcards `*` and `?` and the escape `~`: every
    # other character stands for itself.
    "CREATE OR REPLACE TEMP MACRO "
    "dl_wild(n) AS array_to_string(list_transform(regexp_extract_all(n, "
    "'(?s)~[*?~]|[*?]|[^~*?]+|~'), "
    "lambda tok: CASE WHEN tok = '*' THEN '.*?' WHEN tok = '?' THEN '.' WHEN tok = '~' THEN '~' "
    "WHEN substr(tok, 1, 1) = '~' THEN regexp_replace(substr(tok, 2), " + _ESCAPE + ") "
    "ELSE regexp_replace(tok, " + _ESCAPE + ") END), '')" + ";\n"
    # The place of the first match of the needle in the text, from 1; empty when there is none.
    "CREATE OR REPLACE TEMP MACRO "
    "dl_search(n, t) AS CASE WHEN NOT regexp_matches(t, '(?is)' || dl_wild(n)) THEN NULL "
    "ELSE length(regexp_extract(t, '(?is)^(.*?)(?:' || dl_wild(n) || ')', 1)) + 1 END" + ";\n"
    # `k` characters made of `w`, repeated and cut.
    "CREATE OR REPLACE TEMP MACRO "
    "dl_padding(w, k) AS array_to_string(list_slice(string_split(repeat(w, k // length(w) + 1), "
    "''), 1, k), '')" + ";\n"
    # What comes before or after the `n`-th delimiter, from the end when `n` is negative.
    "CREATE OR REPLACE TEMP MACRO "
    "dl_around(t, d, n, before) AS list_transform([string_split(t, d)], lambda p: "
    "list_transform([CASE WHEN n > 0 THEN n ELSE len(p) + n END], lambda cut: CASE WHEN before "
    "THEN dl_join(list_slice(p, 1, cut), d) ELSE dl_join(list_slice(p, cut + 1, len(p)), d) "
    "END)[1])[1]" + ";\n"
    # The digits of a number in groups of three, from the right.
    "CREATE OR REPLACE TEMP MACRO "
    "dl_group3(w) AS array_to_string(list_reverse(list_transform(range(0, length(w), 3), "
    "lambda i: reverse(substr(reverse(w), i + 1, 3)))), ',')" + ";\n"
    # The text of a number from its digits: `q` is |x| times 10^(d+p) as an integer (empty when the
    # number is too large), `negx` is whether x is below zero. `q` is read once.
    "CREATE OR REPLACE TEMP MACRO "
    "dl_format_number(q, negx, d, digits, grp, prefix, percent, suffix) AS "
    "list_transform([q], lambda v: CASE WHEN v IS NULL THEN NULL ELSE "
    "list_transform([CASE WHEN d >= 0 THEN dl_zeros(CAST(v AS VARCHAR), d + 1) "
    "ELSE CAST(v AS VARCHAR) END], lambda p: concat(CASE WHEN negx AND v <> 0 THEN '-' "
    "ELSE '' END, prefix, list_transform([dl_zeros(CASE WHEN d >= 0 THEN substr(p, 1, "
    "length(p) - d) WHEN v = 0 THEN '0' ELSE p || repeat('0', -d) END, digits)], lambda w: "
    "CASE WHEN grp THEN dl_group3(w) ELSE w END)[1], CASE WHEN d > 0 THEN '.' || "
    "substr(p, length(p) - d + 1) ELSE '' END, percent, suffix))[1] END)[1]" + ";\n"
    # A number as the integer of its digits: |x| times 10^(d+p), rounded half away from zero, from
    # its 15 significant digits for a double, exactly for an integer and a decimal; empty when |x|
    # times 10^p is 10^15 or more.
    "CREATE OR REPLACE TEMP MACRO "
    "dl_scaled_double(x, d, p) AS CASE WHEN x = 0 THEN CAST(0 AS HUGEINT) ELSE "
    "list_transform([printf('%.14e', abs(x))], lambda s: CASE WHEN CAST(substr(s, 18) AS BIGINT) "
    "+ p >= 15 THEN NULL ELSE list_transform([CAST(substr(s, 1, 1) || substr(s, 3, 14) AS "
    "HUGEINT)], lambda m: list_transform([CAST(substr(s, 18) AS BIGINT) - 14 + d + p], "
    "lambda sh: CASE WHEN sh >= 0 THEN m * dl_pow10(sh) WHEN sh < -30 THEN CAST(0 AS HUGEINT) "
    "ELSE (m + 5 * dl_pow10(-sh - 1)) // dl_pow10(-sh) END)[1])[1] END)[1] END" + ";\n"
    "CREATE OR REPLACE TEMP MACRO "
    "dl_scaled_integer(x, d, p) AS CASE WHEN abs(CAST(x AS HUGEINT)) * dl_pow10(p) >= "
    "CAST(1000000000000000 AS HUGEINT) THEN NULL WHEN d >= 0 THEN abs(CAST(x AS HUGEINT)) * "
    "dl_pow10(d + p) ELSE (abs(CAST(x AS HUGEINT)) * dl_pow10(p) + 5 * dl_pow10(-d - 1)) // "
    "dl_pow10(-d) END" + ";\n"
    "CREATE OR REPLACE TEMP MACRO "
    "dl_scaled_decimal(x, d, p) AS CASE WHEN abs(x) >= CAST(dl_pow10(15 - p) AS DECIMAL(38, 0)) "
    "THEN NULL ELSE list_transform([CAST(abs(round(x, d + p)) AS VARCHAR)], lambda t: CASE WHEN "
    "d + p >= 0 THEN CAST(split_part(t, '.', 1) || rpad(substr(split_part(t, '.', 2), 1, "
    "d + p), d + p, '0') AS HUGEINT) ELSE CAST(split_part(t, '.', 1) AS HUGEINT) // "
    "dl_pow10(-(d + p)) END)[1] END" + ";\n"
)


def _install_text(connection: duckdb.DuckDBPyConnection) -> None:
    connection.execute(_MACROS_TEXT)


# --- Dates and times (WP-M2-07) ----------------------------------------------------------------
# Dates are real dates from 0001-01-01 to 9999-12-31: a macro gives the empty value (and the
# generator the failure `overflow`) where the result would fall outside.

_LEAP = "(y % 4 = 0 AND (y % 100 <> 0 OR y % 400 = 0))"
_YEAR_OF = (
    "list_transform([((idx % 12) + 12) % 12], lambda mo: list_transform([(idx - mo) // 12], "
    "lambda yr: "
)
_MACROS_DATES = (
    "CREATE OR REPLACE TEMP MACRO "
    "dl_text_time(t) AS CASE WHEN regexp_full_match(t, '([01]?[0-9]|2[0-3]):[0-5][0-9]"
    "(:[0-5][0-9]([.][0-9]{1,6})?)?') THEN TRY_CAST(t AS TIME) END" + ";\n"
    "CREATE OR REPLACE TEMP MACRO "
    "dl_text_naive(t) AS list_transform([CASE WHEN regexp_full_match(t, '" + _STAMP + "') "
    "THEN TRY_CAST(replace(t, 'T', ' ') AS TIMESTAMP) END], lambda r: CASE WHEN year(r) "
    "BETWEEN 1 AND 9999 THEN r END)[1]" + ";\n"
    # A date from a year, a month and a day that may be out of their range: months and days roll
    # over, as in Excel.
    "CREATE OR REPLACE TEMP MACRO "
    "dl_date(y, m, d) AS list_transform([CAST(y AS HUGEINT) * 12 + m - 1], lambda idx: "
    + _YEAR_OF
    + "CASE WHEN yr < 1 OR yr > 9999 OR abs(CAST(d AS HUGEINT) - 1) > 4000000 THEN NULL ELSE "
    "list_transform([make_date(CAST(yr AS INTEGER), CAST(mo + 1 AS INTEGER), 1) + "
    "CAST(d - 1 AS INTEGER)], lambda r: CASE WHEN year(r) BETWEEN 1 AND 9999 THEN r END)[1] "
    "END)[1])[1])[1]" + ";\n"
    "CREATE OR REPLACE TEMP MACRO "
    "dl_time(h, m, s) AS list_transform([CAST(h AS HUGEINT) * 3600 + CAST(m AS HUGEINT) * 60 + s], "
    "lambda tot: CASE WHEN tot < 0 THEN NULL ELSE make_time(CAST((tot % 86400) // 3600 AS "
    "INTEGER), CAST((tot % 3600) // 60 AS INTEGER), CAST(tot % 60 AS DOUBLE)) END)[1]" + ";\n"
    # The day `n` months after a date, the day kept when the month has it and its last day when
    # not (31 January and one month is 28 or 29 February).
    "CREATE OR REPLACE TEMP MACRO "
    "dl_add_months(d, n) AS list_transform([CAST(year(d) AS HUGEINT) * 12 + month(d) - 1 + n], "
    "lambda idx: " + _YEAR_OF + "CASE WHEN yr < 1 OR yr > 9999 THEN NULL ELSE "
    "make_date(CAST(yr AS INTEGER), CAST(mo + 1 AS INTEGER), CAST(least(day(d), day(last_day("
    "make_date(CAST(yr AS INTEGER), CAST(mo + 1 AS INTEGER), 1)))) AS INTEGER)) END)[1])[1])[1]"
    + ";\n"
    "CREATE OR REPLACE TEMP MACRO "
    "dl_eomonth(d, n) AS list_transform([CAST(year(d) AS HUGEINT) * 12 + month(d) - 1 + n], "
    "lambda idx: " + _YEAR_OF + "CASE WHEN yr < 1 OR yr > 9999 THEN NULL ELSE last_day("
    "make_date(CAST(yr AS INTEGER), CAST(mo + 1 AS INTEGER), 1)) END)[1])[1])[1]" + ";\n"
    "CREATE OR REPLACE TEMP MACRO "
    "dl_add_days(d, n) AS CASE WHEN abs(n) > 4000000 THEN NULL ELSE list_transform([d + "
    "CAST(n AS INTEGER)], lambda r: CASE WHEN year(r) BETWEEN 1 AND 9999 THEN r END)[1] END" + ";\n"
    # The complete months from a date to a later one: the end day must reach the start day.
    "CREATE OR REPLACE TEMP MACRO "
    "dl_months_between(s, e) AS (year(e) - year(s)) * 12 + month(e) - month(s) - "
    "CASE WHEN day(e) < day(s) THEN 1 ELSE 0 END" + ";\n"
    # The week of the year when weeks begin on day `s` (Monday is 0): the week of 1 January is 1.
    "CREATE OR REPLACE TEMP MACRO "
    "dl_weeknum(d, s) AS (dayofyear(d) - 1 + (isodow(make_date(year(d), 1, 1)) - 1 - s + 7) % 7) "
    "// 7 + 1" + ";\n"
    # The working days (Monday to Friday) from a date to a later one, both counted.
    "CREATE OR REPLACE TEMP MACRO "
    "dl_networkdays(s, e) AS list_transform([CAST(date_diff('day', s, e) AS BIGINT) + 1], "
    "lambda tot: list_transform([isodow(s) - 1], lambda a: (tot // 7) * 5 + CASE WHEN a < 5 THEN "
    "greatest(least(a + tot % 7, 5) - a, 0) ELSE 0 END + least(greatest(a + tot % 7 - 7, 0), "
    "5))[1])[1]" + ";\n"
    # The working day `n` working days from a date (a Saturday or a Sunday counts as the Friday
    # before when going forward and as the Monday after when going back).
    "CREATE OR REPLACE TEMP MACRO "
    "dl_workday(s, n) AS list_transform([CAST(date_diff('day', DATE '1970-01-01', s) AS "
    "HUGEINT)], lambda ep: list_transform([isodow(s) - 1], lambda w: CASE WHEN n = 0 THEN s "
    "ELSE list_transform([CASE WHEN n > 0 THEN least(w, 4) + n ELSE CASE WHEN w > 4 THEN 0 "
    "ELSE w END + n END], lambda tot: list_transform([(tot - ((tot % 5) + 5) % 5) // 5], "
    "lambda weeks: list_transform([(ep - w) + CASE WHEN n < 0 AND w > 4 THEN 7 ELSE 0 END + "
    "7 * weeks + (tot - 5 * weeks)], lambda r: CASE WHEN r < -719162 OR r > 2932896 THEN NULL "
    "ELSE DATE '1970-01-01' + CAST(r AS INTEGER) END)[1])[1])[1] END)[1])[1]" + ";\n"
    "CREATE OR REPLACE TEMP MACRO "
    "dl_leap(y) AS " + _LEAP + ";\n"
    "CREATE OR REPLACE TEMP MACRO "
    "dl_leaps(y) AS y // 4 - y // 100 + y // 400" + ";\n"
    # The 30/360 day counts: the United States (NASD) method, and the European one.
    "CREATE OR REPLACE TEMP MACRO "
    "dl_30_360_us(a, b) AS list_transform([month(a) = 2 AND day(a) = day(last_day(a))], "
    "lambda fa: list_transform([month(b) = 2 AND day(b) = day(last_day(b))], lambda fb: "
    "list_transform([CASE WHEN fa THEN 30 ELSE day(a) END], lambda d1: list_transform(["
    "CASE WHEN fa AND fb THEN 30 ELSE day(b) END], lambda d2: ((year(b) - year(a)) * 360 + "
    "(month(b) - month(a)) * 30 + CASE WHEN d2 = 31 AND d1 >= 30 THEN 30 ELSE d2 END - "
    "CASE WHEN d1 = 31 THEN 30 ELSE d1 END) / 360.0)[1])[1])[1])[1]" + ";\n"
    "CREATE OR REPLACE TEMP MACRO "
    "dl_30_360_eu(a, b) AS ((year(b) - year(a)) * 360 + (month(b) - month(a)) * 30 + "
    "least(day(b), 30) - least(day(a), 30)) / 360.0" + ";\n"
    # Actual days over the length of the year, or of the years (Excel's rule).
    "CREATE OR REPLACE TEMP MACRO "
    "dl_act_act(a, b) AS list_transform([year(a)], lambda y1: list_transform([year(b)], lambda y2: "
    "date_diff('day', a, b) / CASE WHEN y1 = y2 THEN (CASE WHEN dl_leap(y1) THEN 366.0 ELSE "
    "365.0 END) WHEN y2 = y1 + 1 AND (month(a) > month(b) OR (month(a) = month(b) AND day(a) >= "
    "day(b))) THEN (CASE WHEN (CASE WHEN dl_leap(y1) THEN a <= make_date(y1, 2, 29) AND "
    "b >= make_date(y1, 2, 29) ELSE false END) OR (CASE WHEN dl_leap(y2) THEN a <= "
    "make_date(y2, 2, 29) AND b >= make_date(y2, 2, 29) ELSE false END) THEN 366.0 ELSE 365.0 "
    "END) ELSE ((365.0 * (y2 - y1 + 1) + "
    "(dl_leaps(y2) - dl_leaps(y1 - 1))) / (y2 - y1 + 1)) END)[1])[1]" + ";\n"
    # A local time in a zone as an instant: the first occurrence of a time that happens twice, the
    # offset before the change for a time that does not exist. Only the offsets of the day before
    # and the day after are read, and the one that gives back the same local time is taken.
    "CREATE OR REPLACE TEMP MACRO "
    "dl_local_instant(w, z) AS list_transform([timezone('UTC', w)], lambda t0: list_transform("
    "[t0 - (timezone(z, t0 - INTERVAL 1 DAY) - timezone('UTC', t0 - INTERVAL 1 DAY))], "
    "lambda cb: list_transform([t0 - (timezone(z, t0 + INTERVAL 1 DAY) - timezone('UTC', "
    "t0 + INTERVAL 1 DAY))], lambda ca: CASE WHEN timezone(z, cb) = w AND timezone(z, ca) = w "
    "THEN least(cb, ca) WHEN timezone(z, cb) = w THEN cb WHEN timezone(z, ca) = w THEN ca "
    "ELSE cb END)[1])[1])[1]" + ";\n"
)


def _install_dates(connection: duckdb.DuckDBPyConnection) -> None:
    connection.execute(_MACROS_DATES)
