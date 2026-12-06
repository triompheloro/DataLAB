# SPDX-License-Identifier: AGPL-3.0-or-later
"""Injection tests of the text, date and time functions (NFR-SEC-008; WP-M2-07 acceptance
criterion 5, as WP-M2-06 criterion 3): what a caller writes in a literal, a pattern, a format, a
unit, a zone or a column name is a value or a name, never SQL; a plan that was not written by the
compiler is refused when it is read, not run."""

import datetime as dt
import json
from pathlib import Path
from typing import Any

import datalab_core
import duckdb
import pytest
from datalab_common.errors import ValidationFailedError
from datalab_query.planner.plan import Call, Column, Expression, Literal
from pydantic import TypeAdapter, ValidationError

from .exprkit import Columns, compile_plan, evaluate, run_plan, schema_of, write_table

HOSTILE = [
    "'; DROP TABLE t; --",
    '" OR 1=1 --',
    "x'' OR ''1''=''1",
    "\\'; SELECT 1; --",
    "%s %(name)s ${x} {0} %Y",
    "\n\t",
    ")); COPY t TO '/tmp/x'; --",
    "{:,} {} %-d %",
]
UTC = dt.UTC


def tables(connection: duckdb.DuckDBPyConnection) -> list[Any]:
    return connection.execute("SELECT table_name FROM duckdb_tables()").fetchall()


def written(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


@pytest.mark.req("NFR-SEC-008", "FR-EXPR-004")
@pytest.mark.parametrize("literal", HOSTILE)
def test_a_hostile_literal_is_a_value_in_every_text_function(tmp_path: Path, literal: str) -> None:
    columns: Columns = {"t": ("text", ["abc", literal, None])}
    source = write_table(tmp_path, columns)
    engine = duckdb.connect(":memory:", config={"threads": 1})
    quoted = written(literal)
    for text in (
        f"LEN({quoted})",
        f"LEFT({quoted}, 3)",
        f"UPPER({quoted})",
        f"SUBSTITUTE([t], {quoted}, {quoted})",
        f"SUBSTITUTE({quoted}, {quoted}, {quoted}, 1)",
        f"FIND({quoted}, [t])",
        f"SEARCH({quoted}, [t])",
        f"CONTAINS([t], {quoted})",
        f"REPLACE([t], 1, 1, {quoted})",
        f"CONCAT([t], {quoted})",
        f"TEXTBEFORE([t], {quoted})",
        f"TEXTAFTER([t], {quoted})",
        f"SPLITPART([t], {quoted}, 1)",
        f"PADLEFT([t], 40, {quoted})",
        f"EXACT([t], {quoted})",
        f"REPT({quoted}, 2)",
        f"T({quoted})",
        f"IFERROR(FIND({quoted}, [t]), -1)",
    ):
        plan, _ = compile_plan(text, columns)
        run_plan(tmp_path, source, plan, connection=engine)
        assert tables(engine) == [], text
    assert evaluate(tmp_path, f"LEN({quoted})", columns).values == [len(literal)] * 3
    assert evaluate(tmp_path, f"CONTAINS([t], {quoted})", columns).values == [
        literal in "abc",
        True,
        literal == "",
    ]


@pytest.mark.req("NFR-SEC-008", "FR-EXPR-004")
@pytest.mark.parametrize("literal", HOSTILE)
def test_a_hostile_pattern_is_a_pattern_and_a_hostile_replacement_is_text(
    tmp_path: Path, literal: str
) -> None:
    columns: Columns = {"t": ("text", ["abc", literal, None])}
    source = write_table(tmp_path, columns)
    engine = duckdb.connect(":memory:", config={"threads": 1})
    quoted = written(literal)
    for text in (
        f"REGEXTEST([t], {quoted})",
        f"REGEXEXTRACT([t], {quoted})",
        f'REGEXREPLACE([t], {quoted}, "x")',
        f'REGEXREPLACE([t], "b", {quoted})',
    ):
        result = json.loads(datalab_core.compile_expression(text, schema_of(columns), "T"))
        if not result["ok"]:
            # RE2 refuses it, or the checker's subset does: the query is never built.
            assert result["diagnostics"][0]["code"] in ("invalid_pattern", "invalid_argument")
            continue
        plan, _ = compile_plan(text, columns)
        run_plan(tmp_path, source, plan, connection=engine)
        assert tables(engine) == [], text


@pytest.mark.req("NFR-SEC-008", "FR-EXPR-004")
@pytest.mark.parametrize("literal", HOSTILE)
def test_a_hostile_format_is_refused_and_a_hostile_unit_or_zone_in_the_data_is_a_failure(
    tmp_path: Path, literal: str
) -> None:
    columns: Columns = {
        "d": ("date", [dt.date(2024, 2, 29)] * 2),
        "x": ("datetime", [dt.datetime(2024, 2, 29, 12, tzinfo=UTC)] * 2),
        "z": ("text", [literal, "UTC"]),
    }
    for text in (
        f"TEXT([d], {written(literal)})",
        f'TODATE("2024-01-01", {written(literal)})',
        f'DATEVALUE("2024-01-01", {written(literal)})',
    ):
        result = json.loads(datalab_core.compile_expression(text, schema_of(columns), "T"))
        assert result["ok"] is False or literal == "", text
        if not result["ok"]:
            assert result["diagnostics"][0]["code"] in ("invalid_format", "not_compiled"), text
    source = write_table(tmp_path, columns)
    engine = duckdb.connect(":memory:", config={"threads": 1})
    for text in (
        "DATEADD([d], 1, [z])",
        "DATETRUNC([d], [z])",
        "DATEDIF([d], [d], [z])",
        'CONVERTTZ([x], [z], "UTC")',
        'CONVERTTZ([x], "UTC", [z])',
        "DATEADD([d], 1, " + written(literal) + ")",
        "CONVERTTZ([x], " + written(literal) + ', "UTC")',
    ):
        plan, _ = compile_plan(text, columns)
        values, warnings = run_plan(tmp_path, source, plan, connection=engine)
        assert tables(engine) == [], text
        assert values[0] is None or text.startswith("DATEDIF"), text
        assert any(w.code == "domain" for w in warnings) or text.startswith("DATEDIF"), text


@pytest.mark.req("NFR-SEC-008", "FR-EXPR-004")
def test_a_hostile_column_name_is_a_name_in_the_new_functions(tmp_path: Path) -> None:
    name = 'a"]]; DROP TABLE t; --'
    columns: Columns = {name: ("text", ["Ab", "cd", None]), "n": ("integer", [1, 2, 3])}
    source = write_table(tmp_path, columns)
    engine = duckdb.connect(":memory:", config={"threads": 1})
    ref = "[" + name.replace("]", "]]") + "]"
    plan, _ = compile_plan(f"UPPER({ref}) & LEFT({ref}, [n]) & MID({ref}, 1, 1)", columns)
    values, _ = run_plan(tmp_path, source, plan, connection=engine)
    assert values == ["ABAA", "CDcdc", ""]  # the empty value joins as the empty text
    assert tables(engine) == []
    plan, _ = compile_plan(f'REGEXTEST({ref}, "^a")', columns)
    assert run_plan(tmp_path, source, plan, connection=engine)[0] == [False, False, False]


def call(op: str, kind: str, *args: Any, of: str | None = None) -> Call:
    return Call(op=op, type=kind, of=of, args=tuple(args))  # type: ignore[arg-type]


@pytest.mark.req("NFR-SEC-008", "FR-EXPR-004")
def test_a_plan_that_names_an_operation_outside_the_list_is_refused_when_read() -> None:
    plan = {
        "kind": "call", "op": "len", "type": "integer",
        "args": [{"kind": "literal", "value": "x"}],
    }  # fmt: skip
    adapter = TypeAdapter(Expression)
    assert adapter.validate_python(plan).op == "len"  # type: ignore[union-attr]
    for bad in (
        {**plan, "op": "len; DROP TABLE t"},
        {**plan, "op": "regexp_matches"},
        {**plan, "args": []},
        {**plan, "args": plan["args"] * 2},
        {**plan, "op": "left", "args": plan["args"] * 3},
        {**plan, "op": "converttz", "args": plan["args"] * 2},
        {**plan, "op": "today", "args": plan["args"]},
    ):
        with pytest.raises(ValidationError):
            adapter.validate_python(bad)


@pytest.mark.req("NFR-SEC-008", "FR-EXPR-004")
@pytest.mark.parametrize(
    "build",
    [
        # A pattern that is not a text written in the plan, or that RE2 refuses.
        lambda: call("regextest", "boolean", Column(name="t"), Column(name="t")),
        lambda: call("regextest", "boolean", Column(name="t"), Literal(value="(")),
        lambda: call("regextest", "boolean", Column(name="t"), Literal(value="(?=a)")),
        lambda: call("regextest", "boolean", Column(name="t"), Literal(value=None)),
        lambda: call(
            "regexextract", "text", Column(name="t"), Literal(value="(a)"), Column(name="n")
        ),
        lambda: call(
            "regexreplace", "text", Column(name="t"), Literal(value="a"), Column(name="t")
        ),
        lambda: call(
            "regexreplace", "text", Column(name="t"), Literal(value="a"), Literal(value="\\")
        ),
        # A format that is not one the compiler writes.
        lambda: call("text_date", "text", Column(name="t"), Literal(value="not json"), of="date"),
        lambda: call(
            "text_date", "text", Column(name="t"), Literal(value='[["x","%Y%"]]'), of="date"
        ),
        lambda: call(
            "text_date", "text", Column(name="t"), Literal(value='[["t","%s"]]'), of="date"
        ),
        lambda: call("text_date", "text", Column(name="t"), Literal(value='[["l", 5]]'), of="date"),
        lambda: call("text_date", "text", Column(name="t"), Column(name="t"), of="date"),
        lambda: call(
            "text_number",
            "text",
            Column(name="n"),
            Literal(value='[5, 1, false, 0, false, ""]'),
            of="integer",
        ),
        lambda: call(
            "text_number",
            "text",
            Column(name="n"),
            Literal(value='["", 99, false, 0, false, ""]'),
            of="integer",
        ),
        lambda: call(
            "text_number",
            "text",
            Column(name="n"),
            Literal(value='["", 1, false, 40, false, ""]'),
            of="integer",
        ),
        lambda: call("parse_date", "date", Column(name="t"), Literal(value='[["t","hh"]]')),
        lambda: call("parse_date", "date", Column(name="t"), Literal(value="%Y-%m-%d")),
    ],
)
def test_a_plan_that_the_compiler_could_not_have_written_is_refused_before_it_runs(
    tmp_path: Path, build: Any
) -> None:
    columns: Columns = {"t": ("text", ["abc", "x"]), "n": ("integer", [1, 2])}
    source = write_table(tmp_path, columns)
    engine = duckdb.connect(":memory:", config={"threads": 1})
    try:
        plan = build()
    except ValidationError:
        return  # refused when the plan is read
    with pytest.raises(ValidationFailedError):
        run_plan(tmp_path, source, plan, connection=engine)
    assert tables(engine) == []
