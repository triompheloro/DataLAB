# SPDX-License-Identifier: AGPL-3.0-or-later
"""Regressions found in review of WP-M2-07 (FR-EXPR-004): the longest instance, a group the engine
refuses, instants and dates out of the years 1 to 9999, results of more than 32,767 characters,
the cost of the digits of a number, the letters of a word, the escape of SEARCH."""

import datetime as dt
import json
import time
from pathlib import Path

import datalab_core
import pytest
from datalab_common.errors import ValidationFailedError
from datalab_query.planner.plan import Call, Column, Literal

from .exprkit import Columns, compile_plan, evaluate, run_plan, schema_of, write_table

UTC = dt.UTC
MAX = 32767


@pytest.mark.req("FR-EXPR-004")
def test_the_longest_instance_does_not_overflow(tmp_path: Path) -> None:
    columns: Columns = {
        "t": ("text", ["a-b-c"] * 4),
        "n": ("integer", [-(2**63), 2**63 - 1, 2, -2]),
    }
    for text, want in (
        ('TEXTBEFORE([t], "-", [n])', [None, None, "a-b", "a"]),
        ('TEXTAFTER([t], "-", [n])', [None, None, "c", "b-c"]),
    ):
        outcome = evaluate(tmp_path, text, columns)
        assert outcome.values == want
        assert outcome.warnings == {"not_available": 2}


@pytest.mark.req("FR-EXPR-004")
def test_a_group_above_nine_or_missing_from_the_pattern_and_a_bad_replacement_are_refused(
    tmp_path: Path,
) -> None:
    columns: Columns = {"t": ("text", ["abc"])}
    source = write_table(tmp_path, columns)

    def forged(pattern: str, third: object, op: str = "regexextract") -> Call:
        return Call(
            op=op,  # type: ignore[arg-type]
            type="text",
            args=(Column(name="t"), Literal(value=pattern), Literal(value=third)),  # type: ignore[arg-type]
        )

    many = "(a)" * 12
    for plan in (
        forged(many, 10),
        forged(many, 11),
        forged("(a)", 2),
        forged("a", 1),
        forged("(a)(?:b)", 2),
        forged("\\(a\\)", 1),
        forged("[(](a)", 2),
        forged("(a)", "\\2", "regexreplace"),
        forged("a", "\\1", "regexreplace"),
    ):
        with pytest.raises(ValidationFailedError):
            run_plan(tmp_path, source, plan)
    for plan in (
        forged(many, 9),
        forged("(a)(?P<n>b)", 2),
        forged("\\(a\\)", 0),
        forged("[(](a)", 1),
        forged("\\Q(\\E(a)", 1),
        forged("(a)", "\\1\\\\\\0", "regexreplace"),
    ):
        run_plan(tmp_path, source, plan)


@pytest.mark.req("FR-EXPR-004")
def test_the_group_count_of_the_generator_is_the_one_of_the_checker(tmp_path: Path) -> None:
    root = tmp_path
    columns: Columns = {"t": ("text", ["a"])}
    source = write_table(root, columns)
    patterns = [
        "(a)", "(a)(b)", "(?:a)(b)", "(?P<n>a)(b)", "[(](a)", "\\\\(a)", "\\Q((\\E(a)", "(a(b)c)",
        "(?i)(a)", "(?i:(a))", "[^)](a)", "[]()](a)", "a|(b)|(c)", "((((a))))", "(a){2}(b)",
    ]  # fmt: skip
    for pattern in patterns:
        quoted = '"' + pattern.replace('"', '""') + '"'
        counted = 0
        while True:
            text = f"REGEXEXTRACT([t], {quoted}, {counted + 1})"
            result = json.loads(datalab_core.compile_expression(text, schema_of(columns), "T"))
            if not result["ok"]:
                break
            counted += 1
        plan, _ = compile_plan(f"REGEXEXTRACT([t], {quoted}, {counted})", columns)
        run_plan(root, source, plan)
        assert isinstance(plan, Call)
        forged = plan.model_copy(update={"args": (*plan.args[:2], Literal(value=counted + 1))})
        with pytest.raises(ValidationFailedError):
            run_plan(root, source, forged)


@pytest.mark.req("FR-EXPR-004")
def test_instants_outside_the_years_1_to_9999_are_an_overflow(tmp_path: Path) -> None:
    x = [
        dt.datetime(1, 1, 1, 0, 0, tzinfo=UTC),
        dt.datetime(9999, 12, 31, 23, 0, tzinfo=UTC),
        dt.datetime(1, 1, 1, 12, 0, tzinfo=UTC),
        dt.datetime(9999, 12, 31, 12, 0, tzinfo=UTC),
        dt.datetime(2024, 5, 5, 12, 0, tzinfo=UTC),
    ]
    columns: Columns = {
        "x": ("datetime", x),
        "a": ("text", ["Asia/Tokyo", "UTC", "UTC", "UTC", "UTC"]),
        "b": ("text", ["UTC", "Asia/Tokyo", "UTC", "America/New_York", "Asia/Tokyo"]),
    }
    outcome = evaluate(tmp_path, "CONVERTTZ([x], [a], [b])", columns)
    assert outcome.values == [
        None,
        None,
        dt.datetime(1, 1, 1, 12, 0, tzinfo=UTC),
        dt.datetime(9999, 12, 31, 7, 0, tzinfo=UTC),
        dt.datetime(2024, 5, 5, 21, 0, tzinfo=UTC),
    ]
    assert outcome.warnings == {"overflow": 2}
    texts: Columns = {
        "s": (
            "text",
            [
                "0001-01-01 00:00:00",
                "9999-12-31 23:59:59",
                "0001-01-01 09:00:00",
                "2024-01-01 00:00:00",
            ],
        ),
        "z": ("text", ["Asia/Tokyo", "America/New_York", "UTC", "Asia/Tokyo"]),
    }
    for text in ("TODATETIME([s], , [z])", 'TODATETIME([s], "yyyy-mm-dd hh:mm:ss", [z])'):
        got = evaluate(tmp_path, text, texts)
        assert got.values == [
            None,
            None,
            dt.datetime(1, 1, 1, 9, 0, tzinfo=UTC),
            dt.datetime(2023, 12, 31, 15, 0, tzinfo=UTC),
        ], text
        assert got.warnings == {"overflow": 2}, text


@pytest.mark.req("FR-EXPR-004")
def test_a_text_date_of_year_0_is_not_a_date(tmp_path: Path) -> None:
    columns: Columns = {"s": ("text", ["0000-01-01", "0001-01-01", "9999-12-31", "0000-12-31"])}
    for text in ("DATEVALUE([s])", "TODATE([s])", 'TODATE([s], "yyyy-mm-dd")'):
        got = evaluate(tmp_path, text, columns)
        assert got.values == [None, dt.date(1, 1, 1), dt.date(9999, 12, 31), None], text
        assert got.warnings == {"invalid_conversion": 2}, text
    stamps: Columns = {"s": ("text", ["0000-06-01 00:00:00", "0001-01-01 00:00:00"])}
    for text in ("TODATETIME([s])", 'TODATETIME([s], "yyyy-mm-dd hh:mm:ss")'):
        got = evaluate(tmp_path, text, stamps)
        assert got.values == [None, dt.datetime(1, 1, 1, tzinfo=UTC)], text
        assert got.warnings == {"invalid_conversion": 1}, text
    assert evaluate(tmp_path, "DATEVALUE([s])", {"s": ("text", ["0000-01-01"])}).values == [None]


@pytest.mark.req("FR-EXPR-004")
def test_a_text_of_more_than_32767_characters_is_an_overflow(tmp_path: Path) -> None:
    full, one_more = "x" * MAX, "x" * (MAX + 1)
    columns: Columns = {"t": ("text", [full, one_more, "x" * 16383 + "z", "x" * 16384 + "z", "ab"])}
    for text, want in (
        ('[t] & ""', [full, None, "x" * 16383 + "z", "x" * 16384 + "z", "ab"]),
        ('[t] & "y"', [None, None, "x" * 16383 + "zy", "x" * 16384 + "zy", "aby"]),
        ('CONCAT([t], "y", "z")', [None, None, "x" * 16383 + "zyz", "x" * 16384 + "zyz", "abyz"]),
    ):
        got = evaluate(tmp_path, text, columns)
        # A text of the data that is already too long is an overflow as soon as it is joined.
        assert got.values[2:] == want[2:], text
        assert got.values[1] is None and got.warnings.get("overflow", 0) >= 1, text
    sizes = [16383, 16384]
    joined: Columns = {"t": ("text", [*("x" * n + "z" for n in sizes)])}
    for text, expected in (
        ('SUBSTITUTE([t], "x", "yy")', ["yy" * 16383 + "z", None]),
        ('SUBSTITUTE([t], "x", "yy", 1)', ["yyx" + "x" * 16381 + "z", "yyx" + "x" * 16382 + "z"]),
        ('REGEXREPLACE([t], "x", "yy")', ["yy" * 16383 + "z", None]),
        ('REGEXREPLACE([t], "(x)", "\\1\\1")', ["xx" * 16383 + "z", None]),
        ('REPLACE([t], 1, 0, "yy")', ["yy" + "x" * 16383 + "z", "yy" + "x" * 16384 + "z"]),
    ):
        got = evaluate(tmp_path, text, joined)
        assert got.values == expected, text
    # 32,767 exactly, and one more.
    edge: Columns = {"t": ("text", ["x" * (MAX - 1), "x" * MAX])}
    got = evaluate(tmp_path, 'REPLACE([t], 1, 0, "y")', edge)
    assert got.values == ["y" + "x" * (MAX - 1), None]
    assert got.warnings == {"overflow": 1}


@pytest.mark.req("FR-EXPR-004")
def test_a_giant_text_is_never_built(tmp_path: Path) -> None:
    columns: Columns = {"t": ("text", ["a" * 500_000, "ab" * 3000])}
    started = time.monotonic()
    for text in (
        'SUBSTITUTE([t], "a", "bbbbbbbbbb")',
        'REGEXREPLACE([t], "a", "bbbbbbbbbb")',
        'REGEXREPLACE([t], "(a)", "\\1\\1\\1\\1\\1\\1\\1\\1\\1")',
        "[t] & [t] & [t] & [t]",
        "CONCAT([t], [t], [t])",
    ):
        got = evaluate(tmp_path, text, columns)
        assert got.values[0] is None, text
        assert got.warnings.get("overflow", 0) >= 1, text
    assert time.monotonic() - started < 60


@pytest.mark.req("FR-EXPR-004")
def test_a_date_format_of_more_than_200_items_is_refused_by_the_generator(tmp_path: Path) -> None:
    source = write_table(tmp_path, {"d": ("date", [dt.date(2024, 1, 1)])})
    spec = json.dumps([["t", "d"], ["l", "/"]] * 101)
    plan = Call(
        op="text_date", type="text", of="date", args=(Column(name="d"), Literal(value=spec))
    )
    with pytest.raises(ValidationFailedError):
        run_plan(tmp_path, source, plan)


@pytest.mark.req("FR-EXPR-004")
def test_the_digits_of_many_rows_cost_little(tmp_path: Path) -> None:
    rows = 300_000
    columns: Columns = {
        "x": ("number", [i * 1.37 - 1000 for i in range(rows)]),
        "d": ("date", [dt.date(2024, 1, 1)] * rows),
    }
    started = time.monotonic()
    for text in ("FIXED([x], 2)", 'TEXT([x], "#,##0.00")', 'TEXT([x], "0.0%")'):
        got = evaluate(tmp_path, text, columns)
        assert got.warnings == {}
    assert time.monotonic() - started < 40


@pytest.mark.req("FR-EXPR-004")
def test_marks_are_part_of_a_word_and_a_tilde_escapes_only_wildcards(tmp_path: Path) -> None:
    columns: Columns = {"t": ("text", ["néame", "éCOLE", "x~ay", "x~~y", "a*b", "abc"])}
    assert evaluate(tmp_path, "PROPER([t])", columns).values[:2] == ["Néame", "École"]
    got = evaluate(tmp_path, 'SEARCH("~a", [t])', columns).values
    assert got[2] == 2 and got[5] is None
    assert evaluate(tmp_path, 'SEARCH("~~", [t])', columns).values[3] == 2
    assert evaluate(tmp_path, 'SEARCH("~*", [t])', columns).values[4] == 2
