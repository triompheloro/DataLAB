# SPDX-License-Identifier: AGPL-3.0-or-later
"""Regular expressions of the row context: RE2 syntax, linear time, the same verdict in the checker
of `dl-expr` and in the engine (FR-EXPR-004, WP-M2-07 acceptance criterion 3).

`REGEXTEST`, `REGEXEXTRACT` and `REGEXREPLACE` take a pattern written in the expression. The
checker refuses what RE2 refuses, with its position; it also refuses a few things RE2 accepts
(`SUBSET_REFUSED`): the subset is documented in expression-language.md and is never wider than
the engine's."""

import json
import random
import threading
import time
from pathlib import Path
from typing import Any

import datalab_core
import duckdb
import pytest

from . import exproracle_text as t
from .exprkit import Columns, evaluate, schema_of
from .exproracle import expected

TEXTS: list[str | None] = [
    "abc",
    "ABC",
    "Hello World",
    "éa😀b",
    "日本語テキスト",
    "a1b22c333",
    "2024-02-29",
    "x@y.org",
    "",
    None,
    "line one\nline two",
    "aaaa",
    "Привет, мир",
    "snake_case and CamelCase",
]
COLUMNS: Columns = {"t": ("text", TEXTS)}
ROWS = [{"t": v} for v in TEXTS]


def quote(pattern: str) -> str:
    return '"' + pattern.replace('"', '""') + '"'


def verdict(pattern: str) -> dict[str, Any]:
    """What the checker says of a constant pattern: `{"ok": True}` or its diagnostic."""
    text = f"REGEXTEST([t], {quote(pattern)})"
    result = json.loads(datalab_core.compile_expression(text, schema_of(COLUMNS), "T"))
    if result["ok"]:
        return {"ok": True}
    return {"ok": False, "diagnostic": result["diagnostics"][0]}


def engine_accepts(pattern: str) -> bool:
    try:
        duckdb.connect(":memory:").execute("SELECT regexp_matches('', ?)", [pattern])
    except duckdb.Error:
        return False
    return True


CASES = [
    ('REGEXTEST([t], "b")', lambda r: t.regex_test(r["t"], "b")),
    ('REGEXTEST([t], "^[a-z]+$")', lambda r: t.regex_test(r["t"], "^[a-z]+$")),
    ('REGEXTEST([t], "(?i)hello")', lambda r: t.regex_test(r["t"], "(?i)hello")),
    (
        'REGEXTEST([t], "\\d{4}-\\d{2}-\\d{2}")',
        lambda r: t.regex_test(r["t"], r"\d{4}-\d{2}-\d{2}"),
    ),
    ('REGEXTEST([t], "\\pL+")', lambda r: t.regex_test(r["t"], r"[^\W\d_]+")),
    ('REGEXTEST([t], "^.$")', lambda r: t.regex_test(r["t"], "^.$")),
    ('REGEXTEST([t], "")', lambda r: True),
    ('REGEXEXTRACT([t], "[a-z]+")', lambda r: t.regex_extract(r["t"], "[a-z]+")),
    (
        'REGEXEXTRACT([t], "([a-z])(\\d+)", 2)',
        lambda r: t.regex_extract(r["t"], r"([a-z])(\d+)", 2),
    ),
    (
        'REGEXEXTRACT([t], "([a-z])(\\d+)", 1)',
        lambda r: t.regex_extract(r["t"], r"([a-z])(\d+)", 1),
    ),
    ('REGEXEXTRACT([t], "(a)|(b)", 2)', lambda r: t.regex_extract(r["t"], "(a)|(b)", 2)),
    ('REGEXEXTRACT([t], ".", 0)', lambda r: t.regex_extract(r["t"], ".", 0)),
    ('REGEXEXTRACT([t], "[^ ]+@[^ ]+")', lambda r: t.regex_extract(r["t"], "[^ ]+@[^ ]+")),
    ('REGEXREPLACE([t], "[aeiou]", "_")', lambda r: t.regex_replace(r["t"], "[aeiou]", "_")),
    ('REGEXREPLACE([t], "(\\d+)", "<\\1>")', lambda r: t.regex_replace(r["t"], r"(\d+)", r"<\1>")),
    ('REGEXREPLACE([t], "\\s+", " ")', lambda r: t.regex_replace(r["t"], r"\s+", " ")),
    ('REGEXREPLACE([t], "a", "")', lambda r: t.regex_replace(r["t"], "a", "")),
    ('REGEXREPLACE([t], "(.)(.)", "\\2\\1")', lambda r: t.regex_replace(r["t"], "(.)(.)", r"\2\1")),
    ('REGEXREPLACE([t], "b", "\\\\")', lambda r: t.regex_replace(r["t"], "b", "\\\\")),
]


@pytest.mark.req("FR-EXPR-004")
@pytest.mark.parametrize(("text", "function"), CASES, ids=[c[0] for c in CASES])
def test_regular_expressions_match_the_oracle_on_ordinary_patterns(
    tmp_path: Path, text: str, function: Any
) -> None:
    values, failures = expected(ROWS, function)
    outcome = evaluate(tmp_path, text, COLUMNS)
    assert outcome.values == values, text
    assert outcome.warnings == failures, text


@pytest.mark.req("FR-EXPR-004")
def test_regexextract_without_a_match_is_not_available_and_ifna_replaces_it(
    tmp_path: Path,
) -> None:
    columns: Columns = {"t": ("text", ["a1", "zz", None, ""])}
    outcome = evaluate(tmp_path, 'REGEXEXTRACT([t], "\\d")', columns)
    assert outcome.values == ["1", None, None, None]
    assert outcome.warnings == {"not_available": 3}
    replaced = evaluate(tmp_path, 'IFNA(REGEXEXTRACT([t], "\\d"), "-")', columns)
    assert replaced.values == ["1", "-", "-", "-"]
    assert replaced.warnings == {}


@pytest.mark.req("FR-EXPR-004")
def test_the_pattern_matches_characters_not_bytes(tmp_path: Path) -> None:
    columns: Columns = {"t": ("text", ["é", "😀", "é"])}
    assert evaluate(tmp_path, 'REGEXTEST([t], "^.$")', columns).values == [True, True, False]
    assert evaluate(tmp_path, 'REGEXEXTRACT([t], "^.")', columns).values == ["é", "😀", "e"]


# --- Time ----------------------------------------------------------------------------------------

CATASTROPHIC = [
    "(a+)+$",
    "(a*)*b",
    "(a|aa)+$",
    "(a|a?)+$",
    "(.*a){20}",
    "((a+)+)+$",
    "(a?){30}a{30}",
]


@pytest.mark.req("FR-EXPR-004")
@pytest.mark.parametrize("pattern", CATASTROPHIC)
def test_a_catastrophic_pattern_cannot_hang_a_query(tmp_path: Path, pattern: str) -> None:
    victims = ["a" * n + "!" for n in (30, 200, 5000)] + ["a" * 20000]
    columns: Columns = {"t": ("text", victims * 20)}
    engine = duckdb.connect(":memory:", config={"threads": 1})
    stuck = threading.Event()

    def give_up() -> None:
        stuck.set()
        engine.interrupt()

    guard = threading.Timer(20.0, give_up)
    guard.start()
    started = time.monotonic()
    try:
        outcome = evaluate(
            tmp_path,
            f'REGEXTEST([t], {quote(pattern)}) & REGEXREPLACE([t], {quote(pattern)}, "x")',
            columns,
            connection=engine,
        )
    finally:
        guard.cancel()
    assert not stuck.is_set(), "the query did not finish in 20 seconds"
    assert time.monotonic() - started < 15
    assert len(outcome.values) == len(victims) * 20


# --- Refusals ------------------------------------------------------------------------------------

REFUSED = [
    "(?=a)",
    "(?!a)",
    "(?<=a)",
    "(?<!a)",
    "(a)\\1",
    "\\1",
    "(?>a)",
    "(?<n>a)",
    "\\k<n>",
    "[",
    "(",
    ")",
    "a)",
    "*",
    "a**",
    "a{2,1}",
    "a{1001}",
    "(a{1000}){2}",
    "[z-a]",
    "\\",
    "\\8",
    "(?z)",
    "(?i",
    "\\p{Foo}",
    "[[:foo:]]",
    "\\Q\\E*",
    "\\Z",
    "\\G",
    "\\h",
    "\\e",
    "(?P=n)",
    "(?#comment)",
    "(?x) a",
    "(?P<a-b>x)",
]


@pytest.mark.req("FR-EXPR-004")
@pytest.mark.parametrize("pattern", REFUSED)
def test_a_constant_pattern_that_re2_refuses_is_a_positioned_error(pattern: str) -> None:
    said = verdict(pattern)
    assert said["ok"] is False, pattern
    diagnostic = said["diagnostic"]
    assert diagnostic["code"] == "invalid_pattern"
    assert diagnostic["params"]["function"] == "REGEXTEST"
    assert diagnostic["params"]["argument"] == "2"
    # The span is the pattern as written in the expression: `REGEXTEST([t], ` is 15 characters.
    assert (diagnostic["start"], diagnostic["end"]) == (15, 15 + len(quote(pattern)))
    assert "reason" in diagnostic["params"]
    assert not engine_accepts(pattern) or pattern in SUBSET_REFUSED


@pytest.mark.req("FR-EXPR-004")
def test_the_position_inside_the_pattern_is_given_when_it_is_known() -> None:
    diagnostic = verdict("ab(cd")["diagnostic"]
    assert diagnostic["params"]["offset"] == "2"
    assert verdict("ab]cd")["ok"] is True
    assert verdict("ab)cd")["diagnostic"]["params"]["offset"] == "2"
    assert verdict("a{2,1}")["diagnostic"]["params"]["offset"] == "1"


@pytest.mark.req("FR-EXPR-004")
def test_a_pattern_that_is_not_written_in_the_expression_is_not_compiled() -> None:
    columns: Columns = {"t": ("text", ["a"]), "p": ("text", ["a"])}
    for text in (
        "REGEXTEST([t], [p])",
        'REGEXEXTRACT([t], [p] & "x")',
        'REGEXREPLACE([t], "a", [p])',
        'REGEXREPLACE([t], [p], "a")',
        'REGEXEXTRACT([t], "(a)", LEN([p]))',
    ):
        result = json.loads(datalab_core.compile_expression(text, schema_of(columns), "T"))
        assert result["ok"] is False, text
        assert result["diagnostics"][0]["code"] == "not_compiled", text
        assert result["diagnostics"][0]["params"]["reason"] == "not_constant", text


@pytest.mark.req("FR-EXPR-004")
def test_a_group_the_pattern_does_not_have_and_a_replacement_that_reads_one_are_refused() -> None:
    columns: Columns = {"t": ("text", ["a"])}
    for text in (
        'REGEXEXTRACT([t], "(a)", 2)',
        'REGEXEXTRACT([t], "a", 1)',
        'REGEXEXTRACT([t], "(a)", -1)',
        'REGEXREPLACE([t], "(a)", "\\2")',
        'REGEXREPLACE([t], "a", "\\1")',
        'REGEXREPLACE([t], "a", "\\")',
        'REGEXREPLACE([t], "a", "\\x")',
    ):
        result = json.loads(datalab_core.compile_expression(text, schema_of(columns), "T"))
        assert result["ok"] is False, text
        assert result["diagnostics"][0]["code"] in ("invalid_argument", "invalid_pattern"), text


# --- The checker and the engine give the same verdict --------------------------------------------

# Patterns that RE2 accepts and the checker refuses: the documented subset.
SUBSET_REFUSED = {"\\C", "(?)", "(?P<1>x)", "(?P<a>x)(?P<a>y)"}

CORPUS = [
    "a",
    "abc",
    "a|b",
    "|",
    "a||b",
    "()",
    "(|)",
    "(?:x)",
    "(?i)x",
    "(?m)^x",
    "(?s).",
    "(?U)x+",
    "(?-i)x",
    "(?i-s:x)",
    "(?P<n>x)",
    "x*",
    "x+",
    "x?",
    "x*?",
    "x+?",
    "x??",
    "x{2}",
    "x{2,}",
    "x{2,3}",
    "x{2}?",
    "x{0}",
    "x{1000}",
    "(x{0}){1000}",
    "(x{10}){10}",
    "((a{10}){10}){10}",
    "(a{10}){10}{1}",
    "[abc]",
    "[^abc]",
    "[a-z]",
    "[a-]",
    "[-a]",
    "[]a]",
    "[^]a]",
    "[a-z-9]",
    "[\\d]",
    "[^\\d]",
    "[\\w\\s]",
    "[[:alpha:]]",
    "[[:^alpha:]]",
    "[[:word:]]",
    "[\\x41-\\x5a]",
    "[\\pL]",
    "[\\PL]",
    "[\\p{Lu}]",
    "[[.a.]]",
    "\\d",
    "\\D",
    "\\w",
    "\\W",
    "\\s",
    "\\S",
    "\\b",
    "\\B",
    "\\A",
    "\\z",
    "\\pL",
    "\\PL",
    "\\pN",
    "\\p{L}",
    "\\p{^L}",
    "\\p{Lu}",
    "\\P{Lu}",
    "\\p{Nd}",
    "\\x41",
    "\\x{41}",
    "\\x{10FFFF}",
    "\\Qa.b\\E",
    "\\Qab",
    "\\n",
    "\\r",
    "\\t",
    "\\f",
    "\\v",
    "\\a",
    "\\0",
    "\\07",
    "\\.",
    "\\-",
    "\\_",
    "\\:",
    "\\ ",
    "^",
    "$",
    ".",
    "^*",
    "(a)(b)(c)",
    "(?P<x>a)(?P<y>b)",
    "[a-\\x{10FFFF}]",
    "a{,3}",
    "a{a}",
    "a{",
    "a{1",
    "a{1,",
    "{",
    "}",
    "]",
    "a}",
    "x{1,2}{3}",
    "x**",
    "x*+",
    "x{1001}",
    "x{2,1}",
    "(a{1000}){2}",
    "\\8",
    "\\1",
    "\\Z",
    "\\G",
    "\\X",
    "\\R",
    "\\h",
    "\\e",
    "\\u0041",
    "\\é",
    "\\x{110000}",
    "\\xZ",
    "\\E",
    "[",
    "(",
    ")",
    "[]",
    "[z-a]",
    "[a-\\d]",
    "[[:foo:]]",
    "(?#c)x",
    "(?x) x",
    "(?z)x",
    "(?i",
    "(?=x)",
    "(?!x)",
    "(?<=x)",
    "(?<n>x)",
    "(?P=n)",
    "(?>x)",
    "\\pX",
    "\\p{Foo}",
    "\\p{IsL}",
    "\\k<n>",
    "\\<",
    "\\>",
    "\\N",
    "(?P<a-b>x)",
]


@pytest.mark.req("FR-EXPR-004")
@pytest.mark.parametrize("pattern", CORPUS)
def test_the_checker_never_accepts_what_the_engine_refuses(pattern: str) -> None:
    said = verdict(pattern)["ok"]
    engine = engine_accepts(pattern)
    if said:
        assert engine, f"the checker accepts {pattern!r}, the engine refuses it"
    elif engine:
        assert pattern in SUBSET_REFUSED, f"{pattern!r} is valid RE2 and not in the subset list"


@pytest.mark.req("FR-EXPR-004")
def test_the_checker_agrees_with_the_engine_on_generated_patterns() -> None:
    pieces = [
        "a",
        "b",
        ".",
        "*",
        "+",
        "?",
        "{2}",
        "{1,3}",
        "{,2}",
        "{",
        "}",
        "(",
        ")",
        "[",
        "]",
        "^",
        "$",
        "|",
        "\\d",
        "\\",
        "\\p{L}",
        "(?i)",
        "(?:",
        "(?P<n>",
        "-",
        "\\b",
        "[a-z]",
        "[^a]",
        "\\.",
        "(?s)",
        "{1000}",
        "{999}",
        "x",
        "\\pL",
        "\\x41",
        "\\Q",
        "\\E",
        "[:alpha:]",
        "[[:digit:]]",
        "é",
        "😀",
        "\\n",
    ]
    rng = random.Random(20260506)  # noqa: S311 - a fixed seed, not a secret
    checked = accepted = 0
    for _ in range(3000):
        pattern = "".join(rng.choice(pieces) for _ in range(rng.randint(1, 7)))
        if verdict(pattern)["ok"]:
            accepted += 1
            assert engine_accepts(pattern), pattern
        checked += 1
    assert accepted > 400, accepted
    assert checked == 3000
