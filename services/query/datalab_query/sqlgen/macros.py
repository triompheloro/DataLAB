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
        "CASE WHEN regexp_full_match(t, '" + _DATE + "') THEN TRY_CAST(t AS DATE) END"
    )
    connection.execute(
        "CREATE OR REPLACE TEMP MACRO dl_text_datetime(t) AS "
        "CASE WHEN regexp_full_match(t, '" + _STAMP + "') "
        "THEN timezone('UTC', TRY_CAST(replace(t, 'T', ' ') AS TIMESTAMP)) "
        "WHEN regexp_full_match(t, '" + _STAMP + _ZONE + "') "
        "THEN TRY_CAST(replace(t, 'T', ' ') AS TIMESTAMPTZ) END"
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
