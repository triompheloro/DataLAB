# SPDX-License-Identifier: AGPL-3.0-or-later
"""The text functions of the row context, compiled by `dl-expr` and run by DuckDB, against the
expected values of an independent oracle (`exproracle_text`): FR-EXPR-004, WP-M2-07 acceptance
criteria 1 and 4. The fixture has accents, combining marks, non-Latin scripts and characters
outside the basic plane: a character is a code point, never a byte and never a grapheme."""

import decimal
from collections.abc import Callable
from pathlib import Path
from typing import Any

import duckdb
import pytest

from . import exproracle_text as t
from .exprkit import Columns, compile_plan, evaluate, write_table
from .exproracle import expected

D = decimal.Decimal
TEXTS: list[str | None] = [
    "",
    None,
    "abc",
    "ABC",
    "Hello World",
    "  a   b  ",
    "éa😀b",
    "café au lait",
    "日本語テキスト",
    "ÜNÏCODE école",
    "ΑΒΓ αβγ ΣΑΣ",
    "a,b,,c",
    "aXbXc XbX",
    "line\nbreak\ttab\x01\x1f",
    "o'neil mc-donald 12abc",
    "😀😀😀",
    "Привет, мир",
    "x*y?z~w",
]
OTHERS: list[str | None] = [
    "b",
    "",
    "B",
    None,
    "o",
    " ",
    "😀",
    "́",
    "語",
    "ï",
    "Σ",
    ",",
    "X",
    "\n",
    "'",
    "😀😀",
    "ет",
    "*",
]
COUNTS: list[int | None] = [0, 1, 2, 3, 5, -1, None, 2, 10, 4, 1, 3, 0, 2, 7, 1, 2, 3]
STARTS: list[int | None] = [1, 2, 1, 3, 1, 1, 2, None, 1, 4, 1, 0, 2, 1, 5, 1, 3, 2]
ROWS: list[dict[str, Any]] = [
    {"t": a, "u": b, "n": c, "k": k}
    for a, b, c, k in zip(TEXTS, OTHERS, COUNTS, STARTS, strict=True)
]
COLUMNS: Columns = {
    "t": ("text", [r["t"] for r in ROWS]),
    "u": ("text", [r["u"] for r in ROWS]),
    "n": ("integer", [r["n"] for r in ROWS]),
    "k": ("integer", [r["k"] for r in ROWS]),
}
Case = tuple[str, Callable[[dict[str, Any]], Any]]


@pytest.fixture(scope="module")
def root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("text")


@pytest.fixture(scope="module")
def table(root: Path) -> Any:
    return write_table(root, COLUMNS)


def verify(root: Path, table: Any, text: str, function: Callable[[dict[str, Any]], Any]) -> None:
    values, failures = expected(ROWS, function)
    outcome = evaluate(root, text, COLUMNS, source=table)
    assert len(outcome.values) == len(values)
    for row, (got, want) in enumerate(zip(outcome.values, values, strict=True)):
        assert got == want, f"{text} row {row} {ROWS[row]}: got {got!r}, expected {want!r}"
    assert outcome.warnings == failures, text


CASES: list[Case] = [
    # Length and cut, by character (code point): combining marks and astral characters count one.
    ("LEN([t])", lambda r: len(t.s(r["t"]))),
    ("LEN([u])", lambda r: len(t.s(r["u"]))),
    ("LEFT([t])", lambda r: t.left(r["t"], 1)),
    ("LEFT([t], [n])", lambda r: t.left(r["t"], r["n"])),
    ("RIGHT([t])", lambda r: t.right(r["t"], 1)),
    ("RIGHT([t], [n])", lambda r: t.right(r["t"], r["n"])),
    ("MID([t], [k], [n])", lambda r: t.mid(r["t"], r["k"], r["n"])),
    ("MID([t], 2, 3)", lambda r: t.mid(r["t"], 2, 3)),
    ("MID([t], 1, 1000000)", lambda r: t.mid(r["t"], 1, 1000000)),
    ("REPLACE([t], [k], [n], [u])", lambda r: t.replace(r["t"], r["k"], r["n"], r["u"])),
    ('REPLACE([t], 2, 1, "-")', lambda r: t.replace(r["t"], 2, 1, "-")),
    # Case.
    ("UPPER([t])", lambda r: t.upper(r["t"])),
    ("LOWER([t])", lambda r: t.lower(r["t"])),
    ("PROPER([t])", lambda r: t.proper(r["t"])),
    ("UPPER(LOWER([t]))", lambda r: t.upper(t.lower(r["t"]))),
    # Spaces and control characters.
    ("TRIM([t])", lambda r: t.trim(r["t"])),
    ("CLEAN([t])", lambda r: t.clean(r["t"])),
    ("LEN(TRIM([t]))", lambda r: len(t.trim(r["t"]))),
    # Joining.
    ("CONCAT([t], [u])", lambda r: t.s(r["t"]) + t.s(r["u"])),
    (
        'CONCATENATE([t], "-", [u], [n])',
        lambda r: t.s(r["t"]) + "-" + t.s(r["u"]) + ("" if r["n"] is None else str(r["n"])),
    ),
    ('CONCAT("a")', lambda r: "a"),
    ("EXACT([t], [u])", lambda r: t.exact(r["t"], r["u"])),
    ('EXACT([t], "abc")', lambda r: t.exact(r["t"], "abc")),
    ("EXACT([t], UPPER([t]))", lambda r: t.exact(r["t"], t.upper(r["t"]))),
    # Substitute and search.
    ('SUBSTITUTE([t], [u], "_")', lambda r: t.substitute(r["t"], r["u"], "_")),
    ('SUBSTITUTE([t], "X", [u], 2)', lambda r: t.substitute(r["t"], "X", r["u"], 2)),
    (
        'SUBSTITUTE([t], [u], "+", [k])',
        lambda r: t.substitute(r["t"], r["u"], "+", t.count(r["k"])),
    ),
    ("FIND([u], [t])", lambda r: t.find(r["u"], r["t"])),
    ("FIND([u], [t], [k])", lambda r: t.find(r["u"], r["t"], r["k"])),
    ('FIND("b", [t])', lambda r: t.find("b", r["t"])),
    ('SEARCH("b", [t])', lambda r: t.search("b", r["t"])),
    ("SEARCH([u], [t])", lambda r: t.search(r["u"], r["t"])),
    ("SEARCH([u], [t], [k])", lambda r: t.search(r["u"], r["t"], r["k"])),
    ('SEARCH("x?z", [t])', lambda r: t.search("x?z", r["t"])),
    ('SEARCH("a*c", [t])', lambda r: t.search("a*c", r["t"])),
    ('SEARCH("~*", [t])', lambda r: t.search("~*", r["t"])),
    ('SEARCH("~?z", [t])', lambda r: t.search("~?z", r["t"])),
    ("CONTAINS([t], [u])", lambda r: t.contains(r["t"], r["u"])),
    ('CONTAINS([t], "B")', lambda r: t.contains(r["t"], "B")),
    ('CONTAINS([t], "")', lambda r: True),
    ("REPT([u], [n])", lambda r: t.rept(r["u"], r["n"])),
    ('REPT("é😀", 3)', lambda r: "é😀" * 3),
    ("REPT([t], 40000)", lambda r: t.rept(r["t"], 40000)),
    # Codes.
    ("CHAR([n] + 64)", lambda r: t.char(t.count(r["n"]) + 64)),
    ("CHAR([n])", lambda r: t.char(r["n"])),
    ("CODE([t])", lambda r: t.code_of(r["t"])),
    ("UNICHAR([n] * 1000)", lambda r: t.unichar(t.count(r["n"]) * 1000)),
    ("UNICHAR([n] + 128512)", lambda r: t.unichar(t.count(r["n"]) + 128512)),
    ("UNICHAR(55296)", lambda r: t.unichar(55296)),
    ("UNICHAR(1114112)", lambda r: t.unichar(1114112)),
    ("UNICODE([t])", lambda r: t.unicode_of(r["t"])),
    ("T([t])", lambda r: t.s(r["t"])),
    ("T([n])", lambda r: ""),
    ("T([n] > 1)", lambda r: ""),
    # Cutting at a delimiter.
    ("TEXTBEFORE([t], [u])", lambda r: t.textbefore(r["t"], r["u"])),
    ("TEXTAFTER([t], [u])", lambda r: t.textafter(r["t"], r["u"])),
    ("TEXTBEFORE([t], [u], [k])", lambda r: t.textbefore(r["t"], r["u"], r["k"])),
    ("TEXTAFTER([t], [u], [k])", lambda r: t.textafter(r["t"], r["u"], r["k"])),
    ('TEXTBEFORE([t], "X", -1)', lambda r: t.textbefore(r["t"], "X", -1)),
    ('TEXTAFTER([t], "X", -2)', lambda r: t.textafter(r["t"], "X", -2)),
    ('TEXTBEFORE([t], "X", 0)', lambda r: t.textbefore(r["t"], "X", 0)),
    ('SPLITPART([t], ",", [k])', lambda r: t.splitpart(r["t"], ",", r["k"])),
    ("SPLITPART([t], [u], 2)", lambda r: t.splitpart(r["t"], r["u"], 2)),
    ('SPLITPART([t], "X", 3)', lambda r: t.splitpart(r["t"], "X", 3)),
    # Padding.
    ("PADLEFT([t], [n] + 3)", lambda r: t.pad(r["t"], t.count(r["n"]) + 3, " ", True)),
    ('PADLEFT([t], 8, "0")', lambda r: t.pad(r["t"], 8, "0", True)),
    ('PADRIGHT([t], 8, "é😀")', lambda r: t.pad(r["t"], 8, "é😀", False)),
    ("PADRIGHT([t], [k] + 4)", lambda r: t.pad(r["t"], t.count(r["k"]) + 4, " ", False)),
    ('PADLEFT([t], 40000, "x")', lambda r: t.pad(r["t"], 40000, "x", True)),
    ('PADLEFT([t], 6, "")', lambda r: t.pad(r["t"], 6, "", True)),
    ("PADLEFT([t], -1)", lambda r: t.pad(r["t"], -1, " ", True)),
]


@pytest.mark.req("FR-EXPR-004")
@pytest.mark.parametrize(("text", "function"), CASES, ids=[c[0] for c in CASES])
def test_text_functions_match_the_oracle(root: Path, table: Any, text: str, function: Any) -> None:
    verify(root, table, text, function)


NUMBER_COLUMNS: Columns = {
    "x": (
        "number",
        [0.0, 1.5, -1.5, 1234567.891, -1234567.891, 0.005, 2.675, 1e14, 0.4, -0.4, None, 1e15],
    ),
    "i": ("integer", [0, 1, -1, 1234567, -1234567, 5, 12, -3, 999, 1000, None, 10**15]),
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
        ],
    ),
}
NUMBER_ROWS = [
    {"x": x, "i": i, "d": d}
    for x, i, d in zip(
        NUMBER_COLUMNS["x"][1], NUMBER_COLUMNS["i"][1], NUMBER_COLUMNS["d"][1], strict=True
    )
]


@pytest.mark.req("FR-EXPR-004")
@pytest.mark.parametrize(
    ("text", "function"),
    [
        ("FIXED([x])", lambda r: None if r["x"] is None else t.fixed(r["x"], None, False)),
        ("FIXED([x], 0)", lambda r: None if r["x"] is None else t.fixed(r["x"], 0, False)),
        ("FIXED([x], 3, TRUE)", lambda r: None if r["x"] is None else t.fixed(r["x"], 3, True)),
        ("FIXED([x], -2)", lambda r: None if r["x"] is None else t.fixed(r["x"], -2, False)),
        ("FIXED([i], 1)", lambda r: None if r["i"] is None else t.fixed(r["i"], 1, False)),
        ("FIXED([d], 2)", lambda r: None if r["d"] is None else t.fixed(r["d"], 2, False)),
        ("FIXED([d], 0, FALSE)", lambda r: None if r["d"] is None else t.fixed(r["d"], 0, False)),
    ],
)
def test_fixed_matches_the_oracle_and_refuses_what_has_no_15_digits(
    tmp_path: Path, text: str, function: Any
) -> None:
    # An empty value stays empty (a conversion); a number of 10^15 or more has no digits to give.
    values, failures = expected(NUMBER_ROWS, function)
    outcome = evaluate(tmp_path, text, NUMBER_COLUMNS)
    assert outcome.values == values
    assert outcome.warnings == failures


@pytest.mark.req("FR-EXPR-004")
def test_the_empty_text_is_the_empty_value_for_text_functions(tmp_path: Path) -> None:
    columns: Columns = {"t": ("text", [None, ""])}
    assert evaluate(tmp_path, "LEN([t])", columns).values == [0, 0]
    assert evaluate(tmp_path, "UPPER([t])", columns).values == ["", ""]
    assert evaluate(tmp_path, 'CONCAT([t], "a")', columns).values == ["a", "a"]
    assert evaluate(tmp_path, "ISBLANK(UPPER([t]))", columns).values == [False, False]


@pytest.mark.req("FR-EXPR-004")
def test_a_failed_text_function_is_empty_and_counted_once_per_row_and_kind(tmp_path: Path) -> None:
    columns: Columns = {"t": ("text", ["abc", "abd", "xyz"]), "n": ("integer", [-1, 1, -2])}
    outcome = evaluate(tmp_path, "LEFT([t], [n]) & MID([t], [n], 1)", columns)
    assert outcome.values == [None, "a" + "a", None]
    assert outcome.warnings == {"domain": 2}
    # IFERROR replaces any failure; IFNA only the item that is not there.
    assert evaluate(tmp_path, 'IFERROR(LEFT([t], [n]), "?")', columns).values == ["?", "a", "?"]
    found = evaluate(tmp_path, 'IFNA(FIND("b", [t]), 0)', columns)
    assert found.values == [2, 2, 0]
    assert found.warnings == {}
    refused = evaluate(tmp_path, 'IFNA(LEFT([t], [n]), "?")', columns)
    assert refused.values == [None, "a", None]
    assert refused.warnings == {"domain": 2}


@pytest.mark.req("FR-EXPR-004")
def test_case_sensitive_find_and_contains_but_not_search_or_comparison(tmp_path: Path) -> None:
    columns: Columns = {"t": ("text", ["Hello World", "hello world", "HELLO"])}
    assert evaluate(tmp_path, 'FIND("World", [t])', columns).values == [7, None, None]
    assert evaluate(tmp_path, 'SEARCH("world", [t])', columns).values == [7, 7, None]
    assert evaluate(tmp_path, 'CONTAINS([t], "World")', columns).values == [True, False, False]
    assert evaluate(tmp_path, '[t] = "hello world"', columns).values == [True, True, False]
    assert evaluate(tmp_path, 'EXACT([t], "hello world")', columns).values == [False, True, False]


@pytest.mark.req("FR-EXPR-004")
def test_characters_are_code_points_not_bytes_or_clusters(tmp_path: Path) -> None:
    columns: Columns = {"t": ("text", ["é", "é", "😀", "👨‍👩", "日本"])}
    assert evaluate(tmp_path, "LEN([t])", columns).values == [2, 1, 1, 3, 2]
    assert evaluate(tmp_path, "LEFT([t], 1)", columns).values == ["e", "é", "😀", "👨", "日"]
    assert evaluate(tmp_path, "RIGHT([t], 1)", columns).values == ["́", "é", "😀", "👩", "本"]
    assert evaluate(tmp_path, "MID([t], 2, 1)", columns).values == ["́", "", "", "‍", "本"]
    assert evaluate(tmp_path, "UPPER([t])", columns).values == ["É", "É", "😀", "👨‍👩", "日本"]
    assert evaluate(tmp_path, "UNICODE([t])", columns).values == [101, 233, 128512, 128104, 26085]


def sql_size(tmp_path: Path, text: str, columns: Columns) -> int:
    from datalab_query.planner.plan import Project, ProjectItem, Scan
    from datalab_query.sqlgen.relation import build_checked

    source = write_table(tmp_path, columns)
    plan, _ = compile_plan(text, columns)
    node = Project(input=Scan(source=source), items=(ProjectItem(expression=plan, alias="r"),))
    engine = duckdb.connect(":memory:", config={"threads": 1})
    return len(build_checked(engine, node, tmp_path).relation.sql_query())


@pytest.mark.req("FR-EXPR-004", "FR-EXPR-006")
@pytest.mark.parametrize(
    ("template", "base", "kind"),
    [
        ('SUBSTITUTE(MID(UPPER(TRIM({})), 1, 50), "a", "b", 2)', "[t]", "text"),
        ('PROPER(REPLACE({}, 2, 1, "x"))', "[t]", "text"),
        ('TEXTBEFORE(TEXTAFTER({}, "a", 2), "b", -1)', "[t]", "text"),
        ('PADLEFT(RIGHT({}, 5), 9, "ab")', "[t]", "text"),
        ("EDATE(EOMONTH({}, 1), -1)", "[d]", "date"),
        ('WORKDAY(DATEADD({}, 1, "day"), 2)', "[d]", "date"),
        ("DATE(YEAR({}), 1, 1)", "[d]", "date"),
    ],
)
def test_a_nested_function_costs_its_size_and_no_more(
    tmp_path: Path, template: str, base: str, kind: str
) -> None:
    # The operand of a function is read from a stage column wherever it is read twice, so the
    # query of n levels is n times the query of one level (the lesson of the SWITCH review).
    import datetime as dt

    columns: Columns = {"t": ("text", ["abc"]), "d": ("date", [dt.date(2024, 1, 31)])}

    def nested(levels: int) -> str:
        text = base
        for _ in range(levels):
            text = template.replace("{}", text)
        return text

    sizes = [sql_size(tmp_path, nested(levels), columns) for levels in (4, 8, 16)]
    # Doubling the levels at most doubles the text (with room for the constant part).
    assert sizes[1] < 2.3 * sizes[0], sizes
    assert sizes[2] < 2.3 * sizes[1], sizes
