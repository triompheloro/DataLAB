# SPDX-License-Identifier: AGPL-3.0-or-later
"""The functions of the logical, information, math and conversion groups of the expression
language, compiled by `dl-expr` and run by DuckDB, against expected values computed in plain
Python (`exproracle`) over one small fixture (WP-M2-06).

Each case is an expression and the function of the row that gives its value, in Python. A row
where the function raises `Fail` is a row where the specification says the operation fails: the
value is empty and the query counts it (expression-language.md, "Errors in datasets").
"""

import decimal
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from . import exproracle as o
from .exprkit import Columns, evaluate, write_table
from .exproracle import FailError as Fail
from .exproracle import expected, n

D = decimal.Decimal
INT_MAX, INT_MIN = o.INT_MAX, o.INT_MIN
ROWS: list[dict[str, Any]] = [
    {"i": 0, "x": 0.0, "d": D("0.000"), "s": "3", "b": True, "t": "alpha"},
    {"i": 1, "x": 1.005, "d": D("1.005"), "s": "abc", "b": False, "t": "Alpha"},
    {"i": -1, "x": 2.5, "d": D("-2.500"), "s": None, "b": None, "t": ""},
    {"i": 2, "x": -2.5, "d": D("2.675"), "s": " 7 ", "b": True, "t": None},
    {"i": 3, "x": 0.5, "d": None, "s": "1e2", "b": False, "t": "beta"},
    {"i": -7, "x": 1234.5678, "d": D("1234.568"), "s": "", "b": True, "t": "gamma"},
    {"i": 7, "x": -1234.5678, "d": D("-0.500"), "s": "TRUE", "b": False, "t": "ALPHA"},
    {"i": 10, "x": 2.675, "d": D("0.500"), "s": "Abc", "b": None, "t": "a"},
    {"i": 12, "x": None, "d": D("99999.999"), "s": "x", "b": True, "t": "B"},
    {"i": None, "x": 1e-7, "d": D("-1.005"), "s": "12.50", "b": False, "t": "b"},
    {"i": INT_MAX, "x": 1.5, "d": D("5.000"), "s": "-4", "b": True, "t": "c"},
    {"i": INT_MIN, "x": 100.0, "d": D("100.000"), "s": "2024-02-29", "b": None, "t": "C"},
]
COLUMNS: Columns = {
    "i": ("integer", [r["i"] for r in ROWS]),
    "x": ("number", [r["x"] for r in ROWS]),
    "d": ("decimal", [r["d"] for r in ROWS]),
    "s": ("text", [r["s"] for r in ROWS]),
    "b": ("boolean", [r["b"] for r in ROWS]),
    "t": ("text", [r["t"] for r in ROWS]),
}
Case = tuple[str, Callable[[dict[str, Any]], Any]]


@pytest.fixture(scope="module")
def root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("expressions")


@pytest.fixture(scope="module")
def table(root: Path) -> Any:
    return write_table(root, COLUMNS)


def same(actual: Any, wanted: Any) -> bool:
    if isinstance(wanted, bool) or isinstance(actual, bool):
        return actual is wanted
    numeric = (int, float, decimal.Decimal)
    if isinstance(wanted, numeric) and isinstance(actual, numeric):
        if isinstance(wanted, float) or isinstance(actual, float):
            return math.isclose(float(actual), float(wanted), rel_tol=1e-12, abs_tol=1e-300)
        return bool(actual == wanted)
    return bool(actual == wanted)


def verify(root: Path, table: Any, text: str, function: Callable[[dict[str, Any]], Any]) -> None:
    values, failures = expected(ROWS, function)
    outcome = evaluate(root, text, COLUMNS, source=table)
    assert len(outcome.values) == len(values)
    for row, (got, want) in enumerate(zip(outcome.values, values, strict=True)):
        assert same(got, want), f"{text} row {row} {ROWS[row]}: got {got!r}, expected {want!r}"
    assert outcome.warnings == failures, text


def arithmetic(a: Any, b: Any, op: str, real: bool = False) -> Any:
    a, b = n(a), n(b)
    if not real and isinstance(a, int) and isinstance(b, int) and not isinstance(a, bool):
        return o.check_int({"+": a + b, "-": a - b, "*": a * b}[op])
    return o.check_float(
        {"+": float(a) + float(b), "-": float(a) - float(b), "*": float(a) * float(b)}[op]
    )


def divide(a: Any, b: Any) -> float:
    a, b = float(n(a)), float(n(b))
    if b == 0:
        raise Fail("division_by_zero")
    return o.check_float(a / b)


def power(a: Any, b: Any) -> float:
    a, b = float(n(a)), float(n(b))
    if a == 0 and b == 0:
        raise Fail("domain")
    if a == 0 and b < 0:
        raise Fail("division_by_zero")
    if a < 0 and b != math.floor(b):
        raise Fail("domain")
    try:
        return o.check_float(math.pow(a, b))
    except OverflowError:
        raise Fail("overflow") from None


def compare(op: str, a: Any, b: Any, text: bool = False) -> bool:
    if text:
        a, b = o.lower(a) if a is not None else None, o.lower(b) if b is not None else None
        if op in ("=", "<>"):
            same_text = (a or "") == (b or "")
            return same_text if op == "=" else not same_text
    if op in ("=", "<>"):
        equal = (a is None and b is None) or (a is not None and b is not None and a == b)
        return equal if op == "=" else not equal
    if a is None or b is None:
        return False
    return bool({"<": a < b, "<=": a <= b, ">": a > b, ">=": a >= b}[op])


# --- Arithmetic and comparison ---------------------------------------------------------------

ARITHMETIC: list[Case] = [
    ("[i] + 1", lambda r: arithmetic(r["i"], 1, "+")),
    ("[i] - [i]", lambda r: arithmetic(r["i"], r["i"], "-")),
    ("[i] * 3", lambda r: arithmetic(r["i"], 3, "*")),
    ("[i] * [i]", lambda r: arithmetic(r["i"], r["i"], "*")),
    ("[x] + [i]", lambda r: arithmetic(r["x"], r["i"], "+", real=True)),
    ("[x] * [x]", lambda r: arithmetic(r["x"], r["x"], "*", real=True)),
    ("-[i]", lambda r: o.check_int(-n(r["i"]))),
    ("-[x]", lambda r: -float(n(r["x"]))),
    ("+[s]", lambda r: o.parse_number(r["s"]) if r["s"] is not None else 0),
    ("[x] / [i]", lambda r: divide(r["x"], r["i"])),
    ("[i] / 2", lambda r: divide(r["i"], 2)),
    ("[x] ^ 2", lambda r: power(r["x"], 2)),
    ("[i] ^ 2", lambda r: power(r["i"], 2)),
    ("2 ^ [x]", lambda r: power(2, r["x"])),
    ("[x] %", lambda r: float(n(r["x"])) / 100),
    ("50%", lambda r: 0.5),
    ("-[i] ^ 2", lambda r: power(o.check_int(-n(r["i"])), 2)),
    ("2 ^ 3 ^ 2", lambda r: 64.0),
    ("[d] + [d]", lambda r: n(r["d"]) + n(r["d"])),
    ("[d] * 2", lambda r: n(r["d"]) * 2),
    ("[d] + [x]", lambda r: float(n(r["d"])) + float(n(r["x"]))),
    ("[s] + 1", lambda r: float(n(o.parse_number(r["s"]))) + 1),
    ("[b] + 1", lambda r: (1 if r["b"] else 0) + 1),
]


@pytest.mark.req("FR-EXPR-004", "FR-EXPR-006")
@pytest.mark.parametrize(("text", "function"), ARITHMETIC, ids=[c[0] for c in ARITHMETIC])
def test_arithmetic_matches_the_oracle(root: Path, table: Any, text: str, function: Any) -> None:
    verify(root, table, text, function)


def comparing(
    op: str, column: str, other: Any, text: bool = False
) -> Callable[[dict[str, Any]], Any]:
    def function(row: dict[str, Any]) -> bool:
        return compare(
            op,
            row[column],
            row[other[1:-1]] if isinstance(other, str) and other.startswith("<") else other,
            text,
        )

    return function


def compare_cases() -> list[Case]:
    cases: list[Case] = []
    for op in ("=", "<>", "<", "<=", ">", ">="):
        cases.append((f"[i] {op} 3", comparing(op, "i", 3)))
        cases.append((f"[x] {op} [x]", comparing(op, "x", "<x>")))
        cases.append((f'[t] {op} "alpha"', comparing(op, "t", "alpha", text=True)))
        cases.append((f"[b] {op} TRUE", comparing(op, "b", True)))
    return cases


COMPARISONS = [
    *compare_cases(),
    ("[i] = [x]", lambda r: compare("=", r["i"], r["x"])),
    ("[d] = [d]", lambda r: compare("=", r["d"], r["d"])),
    ("[d] < 1", lambda r: compare("<", r["d"], 1)),
    # Empty equals only empty; the empty text is empty (decision of #199).
    ('[t] = ""', lambda r: (r["t"] or "") == ""),
    ("[i] = 0", lambda r: r["i"] == 0),
    ('[t] <> ""', lambda r: (r["t"] or "") != ""),
    # Numbers < text < booleans, never equal across types (S3 F-007, F-008).
    ('[i] = "3"', lambda r: r["i"] is None and False),
    ('[i] < "3"', lambda r: r["i"] is not None),
    ('[i] > "3"', lambda r: False),
    ("[t] > 1", lambda r: r["t"] is not None),
    ("[b] > [t]", lambda r: r["b"] is not None and r["t"] is not None),
    ("[b] = [t]", lambda r: r["b"] is None and r["t"] is None),
]


@pytest.mark.req("FR-EXPR-004", "FR-EXPR-006")
@pytest.mark.parametrize(("text", "function"), COMPARISONS, ids=[c[0] for c in COMPARISONS])
def test_comparison_of_empty_text_and_mixed_types_matches_the_oracle(
    root: Path, table: Any, text: str, function: Any
) -> None:
    verify(root, table, text, function)


# --- Logical -----------------------------------------------------------------------------------


def _all(*parts: bool) -> bool:
    """AND reads every argument, so that an argument that fails fails the call."""
    return all(parts)


def truth(value: Any) -> bool:
    return bool(value) if value is not None else False


LOGICAL: list[Case] = [
    (
        'IF([i] > 2, "big", "small")',
        lambda r: "big" if truth(r["i"] is not None and r["i"] > 2) else "small",
    ),
    ('IF([i] > 2, "big")', lambda r: "big" if r["i"] is not None and r["i"] > 2 else None),
    ("IF([b], [i], -1)", lambda r: r["i"] if truth(r["b"]) else -1),
    (
        "IF([b], [i], [x])",
        lambda r: (float(r["i"]) if r["i"] is not None else None) if truth(r["b"]) else r["x"],
    ),
    ("IF([i] / [i] > 0, 1, 2)", lambda r: 1 if divide(r["i"], r["i"]) > 0 else 2),
    ("IF([b], 1, [i] / 0)", lambda r: 1 if truth(r["b"]) else divide(r["i"], 0)),
    (
        'IFS([i] > 5, "a", [i] > 1, "b", TRUE, "c")',
        lambda r: (
            "a"
            if r["i"] is not None and r["i"] > 5
            else "b"
            if r["i"] is not None and r["i"] > 1
            else "c"
        ),
    ),
    (
        'IFS([i] > 5, "a", [i] > 1, "b")',
        lambda r: (
            "a"
            if r["i"] is not None and r["i"] > 5
            else "b"
            if r["i"] is not None and r["i"] > 1
            else (_ for _ in ()).throw(Fail("not_available"))
        ),
    ),
    ("AND([b], [i] > 0)", lambda r: truth(r["b"]) and r["i"] is not None and r["i"] > 0),
    ("OR([b], [i] > 0)", lambda r: truth(r["b"]) or (r["i"] is not None and r["i"] > 0)),
    ("NOT([b])", lambda r: not truth(r["b"])),
    (
        "XOR([b], [i] > 0, TRUE)",
        lambda r: (truth(r["b"]) + (r["i"] is not None and r["i"] > 0) + 1) % 2 == 1,
    ),
    ("AND([b], [i] / [i] > 0)", lambda r: _all(truth(r["b"]), divide(r["i"], r["i"]) > 0)),
    (
        'SWITCH([i], 1, "one", 2, "two")',
        lambda r: (
            {1: "one", 2: "two"}.get(r["i"])
            if r["i"] in (1, 2)
            else (_ for _ in ()).throw(Fail("not_available"))
        ),
    ),
    (
        'SWITCH([i], 1, "one", 2, "two", "other")',
        lambda r: {1: "one", 2: "two"}.get(r["i"], "other"),
    ),
    (
        'SWITCH([t], "alpha", 1, "b", 2, 0)',
        lambda r: (
            1
            if (r["t"] or "").lower() == "alpha" and r["t"] is not None
            else 2
            if (r["t"] or "").lower() == "b" and r["t"] is not None
            else 0
        ),
    ),
    ("IFERROR([x] / [i], -1)", lambda r: -1.0 if n(r["i"]) == 0 else divide(r["x"], r["i"])),
    ("IFERROR([x], -1)", lambda r: r["x"]),
    ("IFERROR([i] + 1, 0)", lambda r: 0 if r["i"] == INT_MAX else arithmetic(r["i"], 1, "+")),
    ("IFNA(NA(), 5)", lambda r: 5),
    ("IFNA([i] / 0, 5)", lambda r: (_ for _ in ()).throw(Fail("division_by_zero"))),
    ("IFNA(IFS([i] > 100, 1), 0)", lambda r: 1 if r["i"] is not None and r["i"] > 100 else 0),
    (
        "COALESCE([i], [x], 0)",
        lambda r: r["i"] if r["i"] is not None else (r["x"] if r["x"] is not None else 0.0),
    ),
    ('COALESCE([t], "none")', lambda r: r["t"] if r["t"] is not None else "none"),
    ("TRUE()", lambda r: True),
    ("FALSE()", lambda r: False),
]


@pytest.mark.req("FR-EXPR-004", "FR-EXPR-006")
@pytest.mark.parametrize(("text", "function"), LOGICAL, ids=[c[0] for c in LOGICAL])
def test_logical_functions_match_the_oracle(
    root: Path, table: Any, text: str, function: Any
) -> None:
    verify(root, table, text, function)


# --- Information -------------------------------------------------------------------------------


def is_even(value: float | int | None) -> bool:
    return int(n(value)) % 2 == 0


INFORMATION: list[Case] = [
    ("ISBLANK([i])", lambda r: r["i"] is None),
    ("ISBLANK([t])", lambda r: r["t"] is None),
    ("ISBLANK([i] / 0)", lambda r: False),
    ("ISNUMBER([i])", lambda r: r["i"] is not None),
    ("ISNUMBER([x] / [i])", lambda r: r["i"] not in (None, 0)),
    ("ISNUMBER([t])", lambda r: False),
    ("ISTEXT([t])", lambda r: r["t"] is not None),
    ("ISTEXT([i])", lambda r: False),
    ("ISLOGICAL([b])", lambda r: r["b"] is not None),
    ("ISDATE([i])", lambda r: False),
    ("ISERROR([x] / [i])", lambda r: n(r["i"]) == 0),
    ("ISERROR([x])", lambda r: False),
    ("ISERROR(SQRT([x]))", lambda r: n(r["x"]) < 0),
    ("ISNA(NA())", lambda r: True),
    ("ISNA([x] / [i])", lambda r: False),
    ("ISEVEN([i])", lambda r: is_even(r["i"])),
    ("ISODD([i])", lambda r: not is_even(r["i"])),
    ("ISEVEN([x])", lambda r: math.trunc(n(r["x"])) % 2 == 0),
    ("ISODD([d])", lambda r: math.trunc(n(r["d"])) % 2 != 0),
    ("TYPE([i])", lambda r: 1),
    ("TYPE([t])", lambda r: 2),
    ("TYPE([b])", lambda r: 4),
    ("TYPE([x] / [i])", lambda r: 16 if n(r["i"]) == 0 else 1),
]


@pytest.mark.req("FR-EXPR-004", "FR-EXPR-006")
@pytest.mark.parametrize(("text", "function"), INFORMATION, ids=[c[0] for c in INFORMATION])
def test_information_functions_match_the_oracle(
    root: Path, table: Any, text: str, function: Any
) -> None:
    verify(root, table, text, function)


# --- Math --------------------------------------------------------------------------------------


def number(value: Any) -> float:
    return float(n(value))


def sqrt(value: Any) -> float:
    if number(value) < 0:
        raise Fail("domain")
    return math.sqrt(number(value))


def ln(value: Any) -> float:
    if number(value) <= 0:
        raise Fail("domain")
    return math.log(number(value))


def log(value: Any, base: float = 10) -> float:
    if number(value) <= 0 or base <= 0:
        raise Fail("domain")
    if base == 1:
        raise Fail("division_by_zero")
    return math.log10(number(value)) if base == 10 else math.log(number(value)) / math.log(base)


def exp(value: Any) -> float:
    try:
        return o.check_float(math.exp(number(value)))
    except OverflowError:
        raise Fail("overflow") from None


def sign(value: Any) -> int:
    return int(n(value) > 0) - int(n(value) < 0)


def ceiling_multiple(value: Any, significance: float, ceiling: bool) -> float:
    exact, step = o.digits15(number(value)), o.digits15(float(significance))
    if step == 0:
        if ceiling:
            return 0.0
        raise Fail("division_by_zero")
    if exact > 0 and step < 0:
        raise Fail("domain")
    ratio = exact / step
    whole = ratio.to_integral_value(
        rounding=decimal.ROUND_CEILING if ceiling else decimal.ROUND_FLOOR
    )
    return float(whole * step)


def mround(value: Any, multiple: float) -> float:
    exact, step = o.digits15(number(value)), o.digits15(float(multiple))
    if step == 0:
        return 0.0
    if (exact > 0 > step) or (exact < 0 < step):
        raise Fail("domain")
    return float((exact / step).to_integral_value(rounding=decimal.ROUND_HALF_UP) * step)


def even(value: Any) -> float:
    magnitude = math.ceil(abs(number(value)))
    return math.copysign(magnitude + (magnitude % 2), number(value)) if magnitude else 0.0


def odd(value: Any) -> float:
    magnitude = math.ceil(abs(number(value)))
    magnitude = 1 if magnitude == 0 else magnitude + (1 - magnitude % 2)
    return math.copysign(magnitude, number(value)) if number(value) != 0 else 1.0


def as_int(value: Any) -> int:
    whole = math.trunc(number(value))
    if whole < 0:
        raise Fail("domain")
    return whole


def fact(value: Any) -> float:
    whole = as_int(value)
    if whole > 170:
        raise Fail("overflow")
    return float(math.factorial(whole))


def atan2(x: Any, y: Any) -> float:
    if number(x) == 0 and number(y) == 0:
        raise Fail("division_by_zero")
    return math.atan2(number(y), number(x))


MATH: list[Case] = [
    ("ABS([i])", lambda r: o.check_int(abs(n(r["i"])))),
    ("ABS([x])", lambda r: abs(number(r["x"]))),
    ("ABS([d])", lambda r: abs(n(r["d"]))),
    ("SIGN([i])", lambda r: sign(r["i"])),
    ("SIGN([x])", lambda r: sign(r["x"])),
    ("SIGN([d])", lambda r: sign(r["d"])),
    ("SQRT([x])", lambda r: sqrt(r["x"])),
    ("SQRT([i])", lambda r: sqrt(r["i"])),
    ("POWER([x], 2)", lambda r: power(r["x"], 2)),
    ("POWER([i], [x])", lambda r: power(r["i"], r["x"])),
    ("POWER(0, [i])", lambda r: power(0, r["i"])),
    ("EXP([x])", lambda r: exp(r["x"])),
    ("EXP([i])", lambda r: exp(r["i"])),
    ("LN([x])", lambda r: ln(r["x"])),
    ("LOG([x])", lambda r: log(r["x"])),
    ("LOG([x], 2)", lambda r: log(r["x"], 2)),
    ("LOG([x], [x])", lambda r: log(r["x"], number(r["x"]))),
    ("LOG([x], 1)", lambda r: log(r["x"], 1)),
    ("LOG10([x])", lambda r: log(r["x"], 10)),
    ("MOD([i], 3)", lambda r: o.excel_mod(n(r["i"]), 3)),
    ("MOD([i], -3)", lambda r: o.excel_mod(n(r["i"]), -3)),
    ("MOD([i], [i])", lambda r: o.excel_mod(n(r["i"]), n(r["i"]))),
    ("MOD([x], 2)", lambda r: o.excel_mod(number(r["x"]), 2.0)),
    ("MOD([x], -2)", lambda r: o.excel_mod(number(r["x"]), -2.0)),
    ("MOD([d], 2)", lambda r: o.excel_mod(n(r["d"]), 2) if False else _decimal_mod(n(r["d"]), 2)),
    ("QUOTIENT([i], 3)", lambda r: _quotient_int(n(r["i"]), 3)),
    ("QUOTIENT([i], [i])", lambda r: _quotient_int(n(r["i"]), n(r["i"]))),
    ("QUOTIENT([x], 0.5)", lambda r: _quotient_float(number(r["x"]), 0.5)),
    ("DIVIDE([x], [i])", lambda r: None if n(r["i"]) == 0 else divide(r["x"], r["i"])),
    ("DIVIDE([x], [i], -1)", lambda r: -1 if n(r["i"]) == 0 else divide(r["x"], r["i"])),
    ("INT([x])", lambda r: float(math.floor(number(r["x"])))),
    ("INT([i])", lambda r: float(n(r["i"]))),
    ("TRUNC([x])", lambda r: o.round_float(number(r["x"]), 0, "down")),
    ("TRUNC([x], 2)", lambda r: o.round_float(number(r["x"]), 2, "down")),
    ("TRUNC([i], -1)", lambda r: o.round_int(n(r["i"]), -1, "down")),
    ("ROUND([x], 2)", lambda r: o.round_float(number(r["x"]), 2, "half")),
    ("ROUND([x], 0)", lambda r: o.round_float(number(r["x"]), 0, "half")),
    ("ROUND([x], -2)", lambda r: o.round_float(number(r["x"]), -2, "half")),
    ("ROUND([x], 8)", lambda r: o.round_float(number(r["x"]), 8, "half")),
    ("ROUND([i], -1)", lambda r: o.round_int(n(r["i"]), -1, "half")),
    ("ROUND([i], 2)", lambda r: n(r["i"])),
    ("ROUND([d], 2)", lambda r: o.round_decimal(n(r["d"]), 2, "half")),
    ("ROUND([d], -1)", lambda r: o.round_decimal(n(r["d"]), -1, "half")),
    ("ROUNDUP([x], 1)", lambda r: o.round_float(number(r["x"]), 1, "up")),
    ("ROUNDUP([i], -1)", lambda r: o.round_int(n(r["i"]), -1, "up")),
    ("ROUNDUP([d], 1)", lambda r: o.round_decimal(n(r["d"]), 1, "up")),
    ("ROUNDDOWN([x], 1)", lambda r: o.round_float(number(r["x"]), 1, "down")),
    ("ROUNDDOWN([d], 1)", lambda r: o.round_decimal(n(r["d"]), 1, "down")),
    ("MROUND([x], 0.5)", lambda r: mround(r["x"], 0.5)),
    ("MROUND([x], -0.5)", lambda r: mround(r["x"], -0.5)),
    ("MROUND([i], 5)", lambda r: _mround_int(n(r["i"]), 5)),
    ("CEILING([x])", lambda r: ceiling_multiple(r["x"], 1, True)),
    ("CEILING([x], 0.2)", lambda r: ceiling_multiple(r["x"], 0.2, True)),
    ("CEILING([x], -2)", lambda r: ceiling_multiple(r["x"], -2, True)),
    ("CEILING([i], 4)", lambda r: _int_multiple(n(r["i"]), 4, True)),
    ("FLOOR([x])", lambda r: ceiling_multiple(r["x"], 1, False)),
    ("FLOOR([x], 0.2)", lambda r: ceiling_multiple(r["x"], 0.2, False)),
    ("FLOOR([x], 0)", lambda r: ceiling_multiple(r["x"], 0, False)),
    ("FLOOR([i], 4)", lambda r: _int_multiple(n(r["i"]), 4, False)),
    ("EVEN([x])", lambda r: even(r["x"])),
    ("ODD([x])", lambda r: odd(r["x"])),
    ("EVEN([i])", lambda r: _even_int(n(r["i"]), False)),
    ("ODD([i])", lambda r: _even_int(n(r["i"]), True)),
    ("PI()", lambda r: math.pi),
    ("SIN([x])", lambda r: math.sin(number(r["x"]))),
    ("COS([x])", lambda r: math.cos(number(r["x"]))),
    ("TAN([x])", lambda r: math.tan(number(r["x"]))),
    (
        "ASIN([x])",
        lambda r: (
            math.asin(number(r["x"]))
            if abs(number(r["x"])) <= 1
            else (_ for _ in ()).throw(Fail("domain"))
        ),
    ),
    (
        "ACOS([x])",
        lambda r: (
            math.acos(number(r["x"]))
            if abs(number(r["x"])) <= 1
            else (_ for _ in ()).throw(Fail("domain"))
        ),
    ),
    ("ATAN([x])", lambda r: math.atan(number(r["x"]))),
    ("ATAN2([x], [i])", lambda r: atan2(r["x"], r["i"])),
    ("DEGREES([x])", lambda r: math.degrees(number(r["x"]))),
    ("RADIANS([x])", lambda r: math.radians(number(r["x"]))),
    ("GCD([i], 12)", lambda r: _gcd(n(r["i"]), 12)),
    ("LCM([i], 4)", lambda r: _lcm(n(r["i"]), 4)),
    ("FACT([i])", lambda r: fact(r["i"])),
    ("FACT([x])", lambda r: fact(r["x"])),
    ("CLAMP([i], -2, 5)", lambda r: min(max(n(r["i"]), -2), 5)),
    ("CLAMP([x], 0, 1)", lambda r: min(max(number(r["x"]), 0.0), 1.0)),
    ("CLAMP([x], 2, 1)", lambda r: (_ for _ in ()).throw(Fail("domain"))),
]


def _decimal_mod(a: D, d: int) -> D:
    return a % d if a % d == 0 or (a % d > 0) == (d > 0) else a % d + d


def _quotient_int(a: int, d: int) -> int:
    if d == 0:
        raise Fail("division_by_zero")
    return o.check_int(
        int(a / d) if abs(a) < 2**52 else (abs(a) // abs(d)) * (1 if (a < 0) == (d < 0) else -1)
    )


def _quotient_float(a: float, d: float) -> int:
    return int(o.digits15(a) / o.digits15(d))


def _mround_int(value: int, multiple: int) -> int:
    if (value > 0) != (multiple > 0) and value != 0:
        raise Fail("domain")
    return int(D(value) / D(multiple) + (D("0.5") if value >= 0 else D("-0.5"))) * multiple


def _int_multiple(value: int, step: int, ceiling: bool) -> int:
    quotient = D(value) / D(step)
    rounding = decimal.ROUND_CEILING if ceiling else decimal.ROUND_FLOOR
    return o.check_int(int(quotient.to_integral_value(rounding=rounding)) * step)


def _even_int(value: int, odd_wanted: bool) -> int:
    magnitude = abs(value)
    if odd_wanted:
        magnitude = 1 if magnitude == 0 else magnitude + (1 - magnitude % 2)
    else:
        magnitude += magnitude % 2
    return o.check_int(-magnitude if value < 0 else magnitude)


def _gcd(a: int, b: int) -> int:
    if a < 0:
        raise Fail("domain")
    return math.gcd(a, b)


def _lcm(a: int, b: int) -> int:
    if a < 0:
        raise Fail("domain")
    return o.check_int(math.lcm(a, b))


@pytest.mark.req("FR-EXPR-004", "FR-EXPR-006")
@pytest.mark.parametrize(("text", "function"), MATH, ids=[c[0] for c in MATH])
def test_math_functions_match_the_oracle(root: Path, table: Any, text: str, function: Any) -> None:
    verify(root, table, text, function)


# --- Conversion --------------------------------------------------------------------------------


def to_integer_text(text: str | None) -> int | None:
    if text is None:
        return None
    value = o.parse_number(text)
    assert value is not None
    if value != math.floor(value):
        raise Fail("invalid_conversion")
    return int(value)


def to_boolean_text(text: str | None) -> bool | None:
    if text is None:
        return None
    word = text.strip().lower()
    if word in ("true", "false"):
        return word == "true"
    raise Fail("invalid_conversion")


def to_date_text(text: str | None) -> Any:
    import datetime

    if text is None:
        return None
    try:
        if len(text) != 10:
            raise ValueError(text)
        return datetime.date.fromisoformat(text)
    except ValueError:
        raise Fail("invalid_conversion") from None


def number_value(text: str | None, decimal_sep: str = ".", group_sep: str = ",") -> float | None:
    if text is None:
        return None
    if decimal_sep == group_sep:
        raise Fail("invalid_conversion")
    body = text.replace(" ", "")
    if decimal_sep in body and group_sep in body[body.index(decimal_sep) :]:
        raise Fail("invalid_conversion")
    percents = len(body) - len(body.rstrip("%")) if "%" in body else 0
    body = body.replace(group_sep, "").replace(decimal_sep, ".").replace("%", "")
    value = 0.0 if body == "" else o.parse_number(body)
    assert value is not None
    return o.check_float(value / 100**percents)


CONVERSION: list[Case] = [
    ("VALUE([s])", lambda r: o.parse_number(r["s"])),
    ("TONUMBER([s])", lambda r: o.parse_number(r["s"])),
    ("TONUMBER([i])", lambda r: None if r["i"] is None else float(r["i"])),
    ("TONUMBER([d])", lambda r: None if r["d"] is None else float(r["d"])),
    ("TONUMBER([b])", lambda r: None if r["b"] is None else float(r["b"])),
    ("TOINTEGER([s])", lambda r: to_integer_text(r["s"])),
    ("TOINTEGER([x])", lambda r: _to_integer_number(r["x"])),
    ("TOINTEGER([d])", lambda r: _to_integer_decimal(r["d"])),
    ("TOINTEGER([b])", lambda r: None if r["b"] is None else int(r["b"])),
    ("TOTEXT([i])", lambda r: None if r["i"] is None else str(r["i"])),
    ("TOTEXT([x])", lambda r: None if r["x"] is None else o.text_of_number(r["x"])),
    ("TOTEXT([d])", lambda r: None if r["d"] is None else str(r["d"])),
    ("TOTEXT([b])", lambda r: None if r["b"] is None else ("TRUE" if r["b"] else "FALSE")),
    ("TOTEXT([t])", lambda r: r["t"]),
    ("TOBOOLEAN([s])", lambda r: to_boolean_text(r["s"])),
    ("TOBOOLEAN([i])", lambda r: None if r["i"] is None else r["i"] != 0),
    ("TOBOOLEAN([x])", lambda r: None if r["x"] is None else r["x"] != 0),
    ("TODATE([s])", lambda r: to_date_text(r["s"])),
    ("DATEVALUE([s])", lambda r: to_date_text(r["s"])),
    ("NUMBERVALUE([s])", lambda r: number_value(r["s"])),
    ('NUMBERVALUE("2.500,27", ",", ".")', lambda r: 2500.27),
    ('NUMBERVALUE("50%")', lambda r: 0.5),
    ('NUMBERVALUE("1,234.5")', lambda r: 1234.5),
    (
        'NUMBERVALUE("1.234,5.6", ",", ".")',
        lambda r: (_ for _ in ()).throw(Fail("invalid_conversion")),
    ),
    ('NUMBERVALUE("")', lambda r: 0.0),
    ('[s] & "!"', lambda r: (r["s"] or "") + "!"),
    (
        '[i] & "-" & [x]',
        lambda r: (
            ("" if r["i"] is None else str(r["i"]))
            + "-"
            + ("" if r["x"] is None else o.text_of_number(r["x"]))
        ),
    ),
]


def _to_integer_number(value: float | None) -> int | None:
    if value is None:
        return None
    if value != math.floor(value):
        raise Fail("invalid_conversion")
    return int(value)


def _to_integer_decimal(value: D | None) -> int | None:
    if value is None:
        return None
    if value != value.to_integral_value():
        raise Fail("invalid_conversion")
    return int(value)


@pytest.mark.req("FR-EXPR-004", "FR-EXPR-006")
@pytest.mark.parametrize(("text", "function"), CONVERSION, ids=[c[0] for c in CONVERSION])
def test_conversion_functions_match_the_oracle(
    root: Path, table: Any, text: str, function: Any
) -> None:
    verify(root, table, text, function)
