# SPDX-License-Identifier: AGPL-3.0-or-later
# ruff: noqa: E501
# Justification: E501 - prose reasons and SQL snippets stay on one line, so that a case reads as one statement
"""Runs a reference case through the compiler and DuckDB and compares with the expected result."""

import math
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

import compiler
import duckdb
from casebase import Case
from compiler import Security
from exprparse import CompileError

REL = 1e-9


@dataclass
class Outcome:
    case: Case
    status: str  # pass | fail
    reason: str = ""
    sql: str = ""


def norm(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, tuple | list):
        return [norm(v) for v in value]
    if isinstance(value, float) and value == int(value) and abs(value) < 1e15:
        return float(value)
    return value


def same(a: Any, b: Any) -> bool:
    a, b = norm(a), norm(b)
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b or (a == b and type(a) is type(b))
    if isinstance(a, int | float) and isinstance(b, int | float):
        if isinstance(a, float) and (math.isinf(a) or math.isnan(a)):
            return False
        return math.isclose(a, b, rel_tol=REL, abs_tol=REL)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b, strict=True))
    return a == b


def sort_key(row: list[Any]) -> Any:
    return [(v is None, str(norm(v))) for v in row]


def compare(case: Case, got: list[Any], expected: Any) -> str:
    if case.kind == "measure":
        keys = len(case.group_by)
        g = {tuple(map(str, norm(r[:keys]))): r[keys] for r in got}
        e = {tuple(map(str, norm(r[:keys]))): r[keys] for r in expected}
        if set(g) != set(e):
            return f"groups differ: missing {sorted(set(e) - set(g))[:3]}, extra {sorted(set(g) - set(e))[:3]}"
        for k in sorted(e):
            if not same(g[k], e[k]):
                return f"group {k}: got {norm(g[k])!r}, expected {norm(e[k])!r}"
        return ""
    if case.kind == "filter":
        got_keys = [norm(r[0]) for r in got]
        want = [norm(k) for k in expected]
        return "" if got_keys == want else f"{len(got_keys)} rows kept, expected {len(want)}"
    g2 = {str(norm(r[0])): r[1] for r in got}
    e2 = {str(norm(r[0])): r[1] for r in expected}
    if set(g2) != set(e2):
        return "row keys differ"
    bad = [k for k in e2 if not same(g2[k], e2[k])]
    if bad:
        return f"{len(bad)} of {len(e2)} rows differ, first {bad[0]}: got {norm(g2[bad[0]])!r}, expected {norm(e2[bad[0]])!r}"
    return ""


def to_sql(case: Case, security: Security) -> str:
    if case.kind in ("column", "filter") or case.row:
        return compiler.compile_rows(security, case.dataset, case.expr, case.kind)
    return compiler.compile_query(security, case.group_by, case.filters, case.expr)


def run(case: Case, con: duckdb.DuckDBPyConnection, security: Security, expected: Any) -> Outcome:
    sql = ""
    try:
        sql = to_sql(case, security)
    except CompileError as exc:
        if case.kind == "error":
            if exc.code == case.code:
                return Outcome(case, "pass", "", sql)
            return Outcome(
                case, "fail", f"rejected with {exc.code}, expected {case.code}: {exc.message}"
            )
        return Outcome(case, "fail", f"compile error {exc.code}: {exc.message}")
    except Exception as exc:  # any compiler crash is a failure of the case, reported
        return Outcome(case, "fail", f"compiler crash {type(exc).__name__}: {exc}")
    if case.kind == "error":
        return Outcome(case, "fail", f"accepted, expected {case.code}", sql)
    try:
        got = con.execute(sql).fetchall()
    except duckdb.Error as exc:
        return Outcome(case, "fail", f"engine error: {str(exc).splitlines()[0]}", sql)
    reason = compare(case, [list(r) for r in got], expected)
    return Outcome(case, "fail" if reason else "pass", reason, sql)
