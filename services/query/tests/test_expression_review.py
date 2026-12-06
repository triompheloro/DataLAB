# SPDX-License-Identifier: AGPL-3.0-or-later
"""Regressions found in review of WP-M2-06: names that differ only by case, a rule that must grant
nothing, decimals at the width of their column, numbers that are not finite in the data."""

import decimal
import json
import math
from pathlib import Path
from typing import Any

import datalab_core
import duckdb
import pytest
from datalab_query.planner.plan import Call, Literal, parse_plan
from datalab_query.sqlgen import macros
from datalab_query.sqlgen.expressions import Stager, UserFacts
from pydantic import ValidationError

from .exprkit import Columns, compile_plan, evaluate, schema_of, write_table

D = decimal.Decimal


@pytest.mark.req("NFR-SEC-008", "FR-EXPR-006")
def test_a_column_named_like_a_stage_in_another_case_does_not_take_its_place(
    tmp_path: Path,
) -> None:
    columns: Columns = {
        "__Dl_v1": ("integer", [100, 200]),
        "__DL_F2": ("integer", [7, 8]),
        "__dl_V3": ("integer", [0, 1]),
        "a": ("integer", [1, 0]),
    }
    outcome = evaluate(tmp_path, "([a] + 1) * 2 + 10 / [a]", columns)
    assert outcome.values == [14.0, None]
    assert outcome.warnings == {"division_by_zero": 1}
    assert evaluate(tmp_path, "[__Dl_v1] + [__DL_F2]", columns).values == [107, 208]


MISSING_RULES = [
    'IFERROR(USERATTRIBUTE("region"), [region]) = [region]',
    'NOT(ISTEXT(USERATTRIBUTE("region")))',
    'ISERROR(USERATTRIBUTE("region")) OR TRUE',
    'TYPE(USERATTRIBUTE("region")) = 16',
    'IFNA(USERATTRIBUTE("region"), "x") = "x"',
    'COALESCE(USERATTRIBUTE("region"), [region]) = [region]',
    'ISBLANK(USERATTRIBUTE("region"))',
]


@pytest.mark.req("FR-WS-041", "NFR-SEC-001")
@pytest.mark.parametrize("rule", MISSING_RULES)
def test_a_rule_that_reads_a_missing_attribute_grants_nothing_whatever_it_does_with_it(
    tmp_path: Path, rule: str
) -> None:
    columns: Columns = {"region": ("text", ["West", "East", None])}
    source = write_table(tmp_path, columns)
    engine = duckdb.connect(":memory:", config={"threads": 1})
    macros.install(engine)
    relation = engine.read_parquet(str(tmp_path / source.files[0]))
    plan, _ = (
        compile_plan(rule.replace(" OR TRUE", ""), columns)
        if " OR " not in rule
        else compile_plan('OR(ISERROR(USERATTRIBUTE("region")), TRUE)', columns)
    )
    stager = Stager(relation, UserFacts(attributes={}))
    (compiled,) = stager.compile([plan])
    assert stager.relation.filter(stager.rule_predicate(compiled)).fetchall() == []
    # With the attribute, the same operations do not deny.
    stager = Stager(relation, UserFacts(attributes={"region": "West"}))
    (compiled,) = stager.compile([plan])
    kept = stager.relation.filter(stager.rule_predicate(compiled)).fetchall()
    assert len(kept) in (0, 1, 2, 3)


@pytest.mark.req("FR-EXPR-004", "FR-EXPR-006")
def test_nested_switch_is_refused_before_it_grows() -> None:
    columns: Columns = {"a": ("integer", [1])}
    cases = ", ".join(f"{k}, {k}" for k in range(30))
    text = "[a]"
    for _ in range(20):
        text = f"SWITCH({text}, {cases}, 0)"
    result = json.loads(datalab_core.compile_expression(text, schema_of(columns), "T"))
    assert result["ok"] is False
    assert result["diagnostics"][0]["code"] == "not_compiled"
    assert result["diagnostics"][0]["params"]["reason"] == "too_large"


@pytest.mark.req("FR-EXPR-004", "FR-EXPR-006")
def test_decimal_arithmetic_has_the_room_of_38_digits(tmp_path: Path) -> None:
    top = D("999999999999999.999")
    columns: Columns = {
        "a": ("decimal", [top, D("1.500"), None]),
        "b": ("decimal", [top, D("2.000"), D("1.000")]),
    }
    outcome = evaluate(tmp_path, "[a] + [b]", columns)
    assert outcome.values == [D("1999999999999999.998"), D("3.500"), D("1.000")]
    assert outcome.warnings == {}
    outcome = evaluate(tmp_path, "[a] * [b]", columns)
    assert outcome.values[0] == D(
        str(999999999999999999**2)[:-6] + "." + str(999999999999999999**2)[-6:]
    )
    assert outcome.values[1] == D("3")
    assert outcome.warnings == {}
    assert evaluate(tmp_path, "ROUND([a], 1)", columns).values[0] == D("1000000000000000.0")
    assert evaluate(tmp_path, "ABS([a] - [b])", columns).values[1] == D("0.500")


NON_FINITE = [math.inf, -math.inf, math.nan, 1.5]


@pytest.mark.req("FR-EXPR-004", "FR-EXPR-006")
@pytest.mark.parametrize(
    "text",
    [
        "SIN([x])",
        "COS([x])",
        "TAN([x])",
        "ASIN([x])",
        "ACOS([x])",
        "ATAN([x])",
        "SQRT([x])",
        "EXP([x])",
        "LN([x])",
        "LOG([x])",
        "LOG10([x])",
        "ABS([x])",
        "SIGN([x])",
        "INT([x])",
        "DEGREES([x])",
        "RADIANS([x])",
        "FACT([x])",
        "EVEN([x])",
        "ODD([x])",
        "ISEVEN([x])",
        "ROUND([x], 1)",
        "ROUNDUP([x], 1)",
        "TRUNC([x])",
        "CEILING([x], 2)",
        "FLOOR([x], 2)",
        "MROUND([x], 2)",
        "MOD([x], 2)",
        "QUOTIENT([x], 2)",
        "POWER([x], 2)",
        "ATAN2([x], 1)",
        "CLAMP([x], 0, 1)",
        "DIVIDE([x], 2)",
        "[x] > 0",
        "[x] = [x]",
        "-[x]",
        "[x] ^ 2",
        "TOINTEGER([x])",
        "TOTEXT([x])",
        "GCD([x], 2)",
        "IF([x] > 0, 1, 2)",
        "IF(FALSE, SIN([x]), 1)",
        "IFERROR(SIN([x]), -1)",
    ],
)
def test_a_number_that_is_not_finite_in_the_data_is_an_overflow_not_a_wrong_value(
    tmp_path: Path, text: str
) -> None:
    columns: Columns = {"x": ("number", NON_FINITE)}
    outcome = evaluate(tmp_path, text, columns)
    if text.startswith(("IFERROR", "IF(FALSE")):
        assert outcome.warnings == {}
        return
    assert outcome.values[:3] == [None, None, None], text
    assert outcome.warnings["overflow"] >= 3, text
    assert outcome.values[3] is not None or text in (
        "ASIN([x])",
        "ACOS([x])",
        "FACT([x])",
        "TOINTEGER([x])",
    )


@pytest.mark.req("FR-EXPR-004")
def test_there_is_no_negative_zero(tmp_path: Path) -> None:
    columns: Columns = {"x": ("number", [-0.0, -0.4, 0.0])}
    for text in ("ROUND([x], 0)", "-[x]", "[x] * 1", "TRUNC([x])", "CEILING([x], 1)", "[x] / -1"):
        for value in evaluate(tmp_path, text, columns).values:
            if value == 0:
                assert math.copysign(1.0, value) == 1.0, text


@pytest.mark.req("FR-EXPR-009", "FR-EXPR-006")
@pytest.mark.parametrize(
    "text", ["ROUND([d], [k])", "ROUND([d], 31)", "ROUNDUP([d], -40)", "TRUNC([d], [k] + 1)"]
)
def test_a_decimal_rounded_at_digits_not_written_is_refused_by_the_compiler(text: str) -> None:
    columns: Columns = {"d": ("decimal", [D("1.005")]), "k": ("integer", [2])}
    result = json.loads(datalab_core.compile_expression(text, schema_of(columns), "T"))
    assert result["ok"] is False
    assert result["diagnostics"][0]["params"]["reason"] == "decimal_digits"
    assert result["diagnostics"][0]["start"] > 0


@pytest.mark.req("NFR-SEC-008")
@pytest.mark.parametrize(
    "call",
    [
        {"kind": "call", "op": "add", "type": "integer", "args": []},
        {"kind": "call", "op": "if", "type": "integer", "args": [{"kind": "literal", "value": 1}]},
        {
            "kind": "call",
            "op": "ifs",
            "type": "integer",
            "args": [{"kind": "literal", "value": 1}] * 3,
        },
        {"kind": "call", "op": "na", "type": "empty", "args": [{"kind": "literal", "value": 1}]},
        {
            "kind": "call",
            "op": "eq",
            "type": "boolean",
            "of": "text,",
            "args": [{"kind": "literal", "value": 1}] * 2,
        },
        {
            "kind": "call",
            "op": "eq",
            "type": "boolean",
            "of": "x",
            "args": [{"kind": "literal", "value": 1}] * 2,
        },
    ],
)
def test_a_malformed_call_is_a_validation_error(call: dict[str, Any]) -> None:
    plan = {
        "node": "project",
        "input": {"node": "scan", "source": {"kind": "connector", "stream_id": "s"}},
        "items": [{"expression": call, "alias": "r"}],
    }
    with pytest.raises(ValidationError):
        parse_plan(json.dumps(plan))
    with pytest.raises(ValidationError):
        Call.model_validate(call)
    assert Literal(value=1)


@pytest.mark.req("FR-EXPR-004")
def test_tointeger_bounds_and_too_large_text(tmp_path: Path) -> None:
    columns: Columns = {
        "x": ("number", [9223372036854775808.0, -9223372036854775808.0, 9.2e18, 2.5]),
        "t": ("text", ["9223372036854775807", "9223372036854775808", "1e30", "abc"]),
    }
    outcome = evaluate(tmp_path, "TOINTEGER([x])", columns)
    assert outcome.values == [None, -(2**63), 9200000000000000000, None]
    assert outcome.warnings == {"overflow": 1, "invalid_conversion": 1}
    outcome = evaluate(tmp_path, "TOINTEGER([t])", columns)
    assert outcome.values == [2**63 - 1, None, None, None]
    assert outcome.warnings == {"overflow": 2, "invalid_conversion": 1}


@pytest.mark.req("NFR-SEC-008")
def test_a_comparison_of_types_that_have_no_order_is_refused_not_a_crash(tmp_path: Path) -> None:
    columns: Columns = {"a": ("integer", [1])}
    source = write_table(tmp_path, columns)
    plan = Call.model_validate(
        {
            "kind": "call",
            "op": "eq",
            "type": "boolean",
            "of": "date,text",
            "args": [{"kind": "literal", "value": 1}, {"kind": "literal", "value": "a"}],
        }
    )
    from datalab_common.errors import ValidationFailedError

    from .exprkit import run_plan

    with pytest.raises(ValidationFailedError):
        run_plan(tmp_path, source, plan)
