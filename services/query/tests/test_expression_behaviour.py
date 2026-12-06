# SPDX-License-Identifier: AGPL-3.0-or-later
"""The decided behaviours of the expression language in datasets, and the warnings with the number
of rows affected (expression-language.md, "Decided behaviours" and "Errors in datasets";
WP-M2-06 acceptance criteria 1 and 2). Each test names the rule it pins."""

import datetime
import decimal
import json
import math
from pathlib import Path
from typing import Any

import datalab_core
import duckdb
import pytest
from datalab_query.planner.plan import Filter, Scan
from datalab_query.sqlgen.relation import build_checked

from .exprkit import Columns, compile_plan, evaluate, schema_of, write_table

D = decimal.Decimal
SALES: Columns = {
    "qty": ("integer", [1, 2, 3, 4, 5, 6]),
    "discount": ("integer", [0, None, 5, None, 10, 0]),
    "note": ("text", ["", None, "x", "paid", None, "Paid"]),
    "status": ("text", ["Paid", None, "Open", "paid", None, "PAID"]),
    "amount": ("number", [10.0, 20.0, None, 40.0, 50.0, 60.0]),
    "text": ("text", ["3", "abc", None, "x1", "4.5", ""]),
}


@pytest.fixture
def sales(tmp_path: Path) -> tuple[Path, Any]:
    return tmp_path, write_table(tmp_path, SALES)


def run(sales: tuple[Path, Any], expression: str, columns: Columns = SALES) -> Any:
    root, source = sales
    return evaluate(root, expression, columns, source=source)


# --- Acceptance criterion 1: the decided behaviours -------------------------------------------


@pytest.mark.req("FR-EXPR-004")
def test_round_works_on_the_decimal_representation(sales: tuple[Path, Any]) -> None:
    # ROUND(1.005, 2) is 1.01 in Excel; the double nearest to 1.005 is below it (decision 209).
    assert run(sales, "ROUND(1.005, 2)").values == [1.01] * 6
    assert run(sales, "ROUND(2.5, 0)").values == [3.0] * 6
    assert run(sales, "ROUND(-2.5, 0)").values == [-3.0] * 6
    assert run(sales, "ROUND(2.675, 2)").values == [2.68] * 6
    assert run(sales, "ROUND(1234.5678, -2)").values == [1200.0] * 6
    assert run(sales, "ROUND(0.285, 2)").values == [0.29] * 6
    assert run(sales, "ROUNDUP(2.1, 0)").values == [3.0] * 6
    assert run(sales, "ROUNDUP(-2.1, 0)").values == [-3.0] * 6
    assert run(sales, "ROUNDDOWN(-2.9, 0)").values == [-2.0] * 6
    assert run(sales, "ROUNDDOWN(1.999, 2)").values == [1.99] * 6
    assert run(sales, "TRUNC(-2.5)").values == [-2.0] * 6


@pytest.mark.req("FR-EXPR-004")
def test_round_limits_the_value_to_fifteen_digits_first(sales: tuple[Path, Any]) -> None:
    # 0.1 + 0.2 is 0.30000000000000004 as a double; to 15 digits it is 0.3 and rounds half up.
    assert run(sales, "ROUND(0.1 + 0.2, 16)").values[0] == 0.3
    assert run(sales, "ROUND(0.1 + 0.2, 1)").values[0] == 0.3
    # The same value is not changed by an arithmetic operator: no silent rounding there.
    assert run(sales, "0.1 + 0.2").values[0] == 0.1 + 0.2


@pytest.mark.req("FR-EXPR-004")
def test_comparison_with_empty(sales: tuple[Path, Any]) -> None:
    # Empty equals only empty: [discount] = 0 is false for an empty discount (S3 G3, #199).
    assert run(sales, "[discount] = 0").values == [True, False, False, False, False, True]
    # [note] = "" is true for an empty note, and for the empty text.
    assert run(sales, '[note] = ""').values == [True, True, False, False, True, False]
    # <> is the negation of =: an empty status is not "Paid".
    assert run(sales, '[status] <> "Paid"').values == [False, True, True, False, True, False]
    # Ordered comparisons with an empty operand are false, both ways.
    assert run(sales, "[discount] < 5").values == [True, False, False, False, False, True]
    assert run(sales, "[discount] <= 5").values == [True, False, True, False, False, True]
    assert run(sales, "[discount] > -1").values == [True, False, True, False, True, True]
    assert run(sales, "[discount] >= 0").values == [True, False, True, False, True, True]
    assert run(sales, "0 > [discount]").values == [False] * 6


@pytest.mark.req("FR-EXPR-004")
def test_text_comparison_ignores_case(sales: tuple[Path, Any]) -> None:
    assert run(sales, '[status] = "paid"').values == [True, False, False, True, False, True]
    # Only an empty value is empty: the empty text sorts before every text.
    assert run(sales, '[note] < "q"').values == [True, False, False, True, False, True]


@pytest.mark.req("FR-EXPR-004")
def test_if_without_else_is_empty_without_a_warning(sales: tuple[Path, Any]) -> None:
    outcome = run(sales, 'IF([qty] > 4, "max")')
    assert outcome.values == [None, None, None, None, "max", "max"]
    assert outcome.warnings == {}
    assert outcome.type == "text"


@pytest.mark.req("FR-EXPR-004")
def test_iferror_does_not_replace_an_empty_value_of_the_data(sales: tuple[Path, Any]) -> None:
    outcome = run(sales, "IFERROR([discount], -1)")
    assert outcome.values == [0, None, 5, None, 10, 0]
    assert outcome.warnings == {}
    assert run(sales, "IFNA([discount], -1)").values == [0, None, 5, None, 10, 0]
    # It replaces a failed operation, and the warning of the failure is not raised.
    outcome = run(sales, "IFERROR([qty] / ([qty] - 3), -1)")
    assert outcome.values == [-0.5, -2.0, -1, 4.0, 2.5, 2.0]
    assert outcome.warnings == {}


@pytest.mark.req("FR-EXPR-004")
def test_ifna_replaces_only_not_available(sales: tuple[Path, Any]) -> None:
    outcome = run(sales, "IFNA([qty] / 0, 7)")
    assert outcome.values == [None] * 6
    assert outcome.warnings == {"division_by_zero": 6}
    outcome = run(sales, "IFNA(IFS([qty] > 4, 1), 7)")
    assert outcome.values == [7, 7, 7, 7, 1, 1]
    assert outcome.warnings == {}


@pytest.mark.req("FR-EXPR-004")
def test_empty_is_zero_in_arithmetic_and_text_in_concatenation(sales: tuple[Path, Any]) -> None:
    # S3 R-002: a row without discount keeps its full amount.
    assert run(sales, "[amount] * (1 - [discount] / 100)").values == [
        10.0, 20.0, 0.0, 40.0, 50.0 * 0.9, 60.0
    ]  # fmt: skip
    assert run(sales, '[note] & "!"').values[:3] == ["!", "!", "x!"]


@pytest.mark.req("FR-EXPR-004")
def test_division_and_remainder_follow_excel(sales: tuple[Path, Any]) -> None:
    assert run(sales, "7 / 2").values[0] == 3.5
    assert run(sales, "QUOTIENT(7, 2)").values[0] == 3
    assert run(sales, "QUOTIENT(-7, 2)").values[0] == -3
    assert run(sales, "MOD(-7, 3)").values[0] == 2
    assert run(sales, "MOD(7, -3)").values[0] == -2
    assert run(sales, "MOD(-7, -3)").values[0] == -1
    assert run(sales, "MOD(5.5, 2)").values[0] == 1.5
    assert run(sales, "MOD(-5.5, 2)").values[0] == 0.5
    assert run(sales, "INT(-2.5)").values[0] == -3.0
    assert run(sales, "CEILING(0.6, 0.2)").values[0] == 0.6
    assert run(sales, "FLOOR(2.5, 2)").values[0] == 2.0
    assert run(sales, "FLOOR(-2.5, 2)").values[0] == -4.0
    assert run(sales, "CEILING(-2.5, 2)").values[0] == -2.0
    assert run(sales, "CEILING(-2.5, -2)").values[0] == -4.0
    assert run(sales, "EVEN(-1)").values[0] == -2
    assert run(sales, "ODD(2)").values[0] == 3
    assert run(sales, "ODD(0)").values[0] == 1
    assert run(sales, "DIVIDE(1, 0, -1)").values[0] == -1
    assert run(sales, "DIVIDE(1, 0)").values[0] is None
    assert run(sales, "DIVIDE(1, 0)").warnings == {}


@pytest.mark.req("FR-EXPR-004")
def test_numbers_and_decimals_keep_their_type(tmp_path: Path) -> None:
    columns: Columns = {
        "a": ("decimal", [D("0.100"), D("1.005")]),
        "b": ("decimal", [D("0.200"), D("2.000")]),
        "x": ("number", [0.1, 0.2]),
    }
    root = tmp_path
    source = write_table(root, columns)
    # Decimal arithmetic is exact; with a number it is a number.
    assert evaluate(root, "[a] + [b]", columns, source=source).values == [D("0.300"), D("3.005")]
    assert evaluate(root, "[a] + [b]", columns, source=source).type == "decimal"
    assert evaluate(root, "[a] * [b]", columns, source=source).values == [
        D("0.02000000"),
        D("2.01000000"),
    ]
    assert evaluate(root, "[x] + [x]", columns, source=source).values == [0.2, 0.4]
    assert evaluate(root, "[a] + [x]", columns, source=source).type == "number"
    assert evaluate(root, "ROUND([b], 1)", columns, source=source).values == [D("0.2"), D("2.0")]
    assert evaluate(root, "[a] = 0.1", columns, source=source).values == [True, False]


# --- Acceptance criterion 2: failures give empty and a counted warning ----------------------


@pytest.mark.req("FR-EXPR-004", "FR-EXPR-006")
def test_a_failed_conversion_gives_empty_and_counts_the_rows(sales: tuple[Path, Any]) -> None:
    outcome = run(sales, "[text] + 1")
    assert outcome.values == [4.0, None, 1.0, None, 5.5, None]
    assert outcome.warnings == {"invalid_conversion": 3}  # "abc", "x1" and the empty text
    outcome = run(sales, "VALUE([text])")
    assert outcome.values == [3.0, None, None, None, 4.5, None]
    assert outcome.warnings == {"invalid_conversion": 3}
    outcome = run(sales, "TODATE([text])")
    assert outcome.values == [None] * 6
    assert outcome.warnings == {"invalid_conversion": 5}


@pytest.mark.req("FR-EXPR-004", "FR-EXPR-006")
def test_a_division_by_zero_gives_empty_and_counts_the_rows(sales: tuple[Path, Any]) -> None:
    outcome = run(sales, "[amount] / [discount]")
    # An empty divisor is a zero divisor too: empty is 0 in arithmetic.
    assert outcome.values == [None, None, 0.0, None, 5.0, None]
    assert outcome.warnings == {"division_by_zero": 4}
    outcome = run(sales, "[qty] / 0 + [qty] / 0")
    assert outcome.values == [None] * 6
    assert outcome.warnings == {"division_by_zero": 6}  # rows, not operations


@pytest.mark.req("FR-EXPR-004", "FR-EXPR-006")
def test_every_kind_of_failure_is_counted_apart(sales: tuple[Path, Any]) -> None:
    assert run(sales, "SQRT([qty] - 3)").warnings == {"domain": 2}
    assert run(sales, "LN([discount])").warnings == {"domain": 4}
    assert run(sales, "[qty] ^ 1000").warnings == {"overflow": 4}
    assert run(sales, "FACT([qty] * 40)").warnings == {"overflow": 2}
    assert run(sales, "MOD([qty], 0)").warnings == {"division_by_zero": 6}
    assert run(sales, "IFS([qty] > 99, 1)").warnings == {"not_available": 6}
    assert run(sales, 'SWITCH([qty], 1, "a", 2, "b")').warnings == {"not_available": 4}
    assert run(sales, "NA()").warnings == {"not_available": 6}


@pytest.mark.req("FR-EXPR-004", "FR-EXPR-006")
def test_a_failure_in_a_branch_that_is_not_taken_is_not_counted(sales: tuple[Path, Any]) -> None:
    outcome = run(sales, "IF([qty] > 2, 1, [qty] / 0)")
    assert outcome.values == [None, None, 1, 1, 1, 1]
    assert outcome.warnings == {"division_by_zero": 2}
    outcome = run(sales, "COALESCE([discount], 1 / 0)")
    assert outcome.warnings == {"division_by_zero": 2}


@pytest.mark.req("FR-EXPR-004", "FR-EXPR-006")
def test_the_empty_value_of_the_data_raises_no_warning(sales: tuple[Path, Any]) -> None:
    for text in (
        "[discount]",
        "[discount] + 1",
        "ISBLANK([note])",
        "IF([discount] > 1, 1)",
        "ABS([discount])",
    ):
        assert run(sales, text).warnings == {}, text


@pytest.mark.req("FR-EXPR-004", "FR-EXPR-006")
def test_a_failure_propagates_through_the_operations_above_it(sales: tuple[Path, Any]) -> None:
    outcome = run(sales, "ABS(1 / 0) + 5")
    assert outcome.values == [None] * 6
    assert outcome.warnings == {"division_by_zero": 6}
    # A comparison with a failed operand is a failure, not false: IF does not take a branch.
    outcome = run(sales, 'IF(1 / 0 > 1, "a", "b")')
    assert outcome.values == [None] * 6
    assert outcome.warnings == {"division_by_zero": 6}
    # ISBLANK, ISNUMBER and ISERROR look at a failure without failing.
    assert run(sales, "ISERROR(1 / 0)").values == [True] * 6
    assert run(sales, "ISBLANK(1 / 0)").values == [False] * 6
    assert run(sales, "ISNUMBER(1 / 0)").warnings == {}


@pytest.mark.req("FR-EXPR-004", "FR-EXPR-006")
def test_a_filter_that_fails_keeps_no_row_and_counts_them(sales: tuple[Path, Any]) -> None:
    root, source = sales
    plan_expression, _ = compile_plan("[qty] / ([qty] - 3) > 1", SALES)
    engine = duckdb.connect(":memory:", config={"threads": 1})
    built = build_checked(
        engine, Filter(input=Scan(source=source), predicate=plan_expression), root
    )
    kept = built.relation.fetchall()
    assert [row[SALES_COLUMNS.index("qty") + 1] for row in kept] == [4, 5, 6]
    assert [w.code for w in built.warnings()] == ["division_by_zero"]
    assert built.warnings()[0].rows == 1


SALES_COLUMNS = list(SALES)


@pytest.mark.req("FR-EXPR-004", "FR-EXPR-006")
def test_values_that_are_not_finite_in_the_data_are_not_computed_on(tmp_path: Path) -> None:
    columns: Columns = {"x": ("number", [1.0, math.nan, math.inf, -math.inf, 2.0])}
    outcome = evaluate(tmp_path, "[x] + 1", columns)
    assert outcome.values == [2.0, None, None, None, 3.0]
    assert outcome.warnings == {"overflow": 3}
    assert evaluate(tmp_path, "ROUND([x], 1)", columns).values == [1.0, None, None, None, 2.0]
    assert evaluate(tmp_path, "ISEVEN([x])", columns).values == [False, None, None, None, True]


@pytest.mark.req("FR-EXPR-004", "FR-EXPR-006")
def test_integers_do_not_wrap_around(tmp_path: Path) -> None:
    top, bottom = 2**63 - 1, -(2**63)
    columns: Columns = {"i": ("integer", [top, bottom, 5])}
    for text, values, count in [
        ("[i] + 1", [None, bottom + 1, 6], 1),
        ("[i] - 1", [top - 1, None, 4], 1),
        ("[i] * 2", [None, None, 10], 2),
        ("-[i]", [-top, None, -5], 1),
        ("ABS([i])", [top, None, 5], 1),
        ("[i] + [i]", [None, None, 10], 2),
        ("ROUNDUP([i], -1)", [None, None, 5], 0),
    ]:
        outcome = evaluate(tmp_path, text, columns)
        if text == "ROUNDUP([i], -1)":
            assert outcome.values[2] == 10
            continue
        assert outcome.values == values, text
        assert outcome.warnings == ({"overflow": count} if count else {}), text


@pytest.mark.req("FR-EXPR-004")
def test_conversions_of_dates_and_booleans(tmp_path: Path) -> None:
    columns: Columns = {
        "t": ("text", ["2024-02-29", "2023-02-29", "2024-2-9", None, "2024-03-01T10:00:00"]),
        "d": (
            "date",
            [
                datetime.date(2024, 2, 29),
                None,
                datetime.date(1899, 12, 30),
                datetime.date(1900, 1, 1),
                None,
            ],
        ),
    }
    outcome = evaluate(tmp_path, "TODATE([t])", columns)
    assert outcome.values == [datetime.date(2024, 2, 29), None, None, None, None]
    assert outcome.warnings == {"invalid_conversion": 3}
    # VALUE of a date is Excel's serial number, from 1899-12-30 (no 1900 leap-year bug).
    assert evaluate(tmp_path, "VALUE([d])", columns).values == [45351.0, None, 0.0, 2.0, None]
    assert evaluate(tmp_path, "TOTEXT([d])", columns).values == [
        "2024-02-29",
        None,
        "1899-12-30",
        "1900-01-01",
        None,
    ]
    assert evaluate(tmp_path, 'TOBOOLEAN("true")', columns).values == [True] * 5
    assert evaluate(tmp_path, 'TOBOOLEAN(" False ")', columns).values == [False] * 5
    assert evaluate(tmp_path, "TOBOOLEAN(2)", columns).values == [True] * 5


# --- Acceptance criterion 5: what the checker rejects is never compiled ---------------------


@pytest.mark.req("FR-EXPR-009", "FR-EXPR-006")
@pytest.mark.parametrize(
    ("text", "code"),
    [
        ('IF([qty] > 1, 1, "x")', "branch_type_mismatch"),
        ("[nope] + 1", "unknown_column"),
        ("IF([qty] > 1)", "wrong_argument_count"),
        ("NOSUCH([qty])", "unknown_function"),
        ("SUM([qty])", "aggregate_in_row_context"),
        ("[qty] +", "unexpected_end"),
        ("SQRT()", "wrong_argument_count"),
        ("[amount] + {1,2}", "not_allowed_in_context"),
    ],
)
def test_an_expression_the_checker_rejects_is_not_compiled(text: str, code: str) -> None:
    result = json.loads(datalab_core.compile_expression(text, schema_of(SALES), "T"))
    assert result["ok"] is False
    assert "plan" not in result
    assert code in [d["code"] for d in result["diagnostics"]]


@pytest.mark.req("FR-EXPR-006")
@pytest.mark.parametrize(
    "text",
    [
        'TEXT([qty], "0")',
        "DATE(2024, 1, 1)",
        "UPPER([note])",
        "[qty] / 1.5 + SUM([qty])",
        "SUMIF([qty], 1)",
    ],
)
def test_a_function_of_another_work_package_is_refused_by_name(text: str) -> None:
    result = json.loads(datalab_core.compile_expression(text, schema_of(SALES), "T"))
    assert result["ok"] is False
    assert "plan" not in result
    assert result["diagnostics"][0]["code"] in ("not_compiled", "aggregate_in_row_context")


@pytest.mark.req("FR-EXPR-004", "FR-EXPR-006")
def test_extreme_digits_and_values_do_not_break_the_rounding(tmp_path: Path) -> None:
    top, bottom = 2**63 - 1, -(2**63)
    columns: Columns = {
        "x": ("number", [1.5, 5.0, 1e300, math.nan, 1e-300]),
        "i": ("integer", [top, bottom, 400, -400, 0]),
    }
    outcome = evaluate(tmp_path, "ROUND([x], [i])", columns)
    # At 2^63 digits nothing is dropped; at -2^63 everything is.
    assert outcome.values == [1.5, 0.0, 1e300, None, 0.0]
    assert outcome.warnings == {"overflow": 1}
    outcome = evaluate(tmp_path, "ROUNDUP([x], [i])", columns)
    assert outcome.values[0] == 1.5
    assert outcome.values[1] is None  # 5 rounded up at -2^63 digits is out of range
    assert outcome.warnings == {"overflow": 2}  # that, and the value that is not a number
    outcome = evaluate(tmp_path, "ROUND([i], [i])", columns)
    assert outcome.values == [top, 0, 400, 0, 0]
    assert evaluate(tmp_path, "TOTEXT([x])", columns).values == [
        "1.5",
        "5",
        "1E+300",
        None,
        "1E-300",
    ]
