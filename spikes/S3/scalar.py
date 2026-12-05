# SPDX-License-Identifier: AGPL-3.0-or-later
# ruff: noqa: C901, E501
# Justification: E501 - long generated-SQL f-strings and prose stay on one line;  a throwaway function table. One dispatcher per family of functions is clearer
# here than a dozen helpers, and the file is not shipped (spike S3, WP-S3).
"""Scalar translation of the functions that both row and aggregate expressions use.

Each emitter takes the compiled arguments (`Val`) and returns a `Val`. Conventions of the
specification (expression-language.md): empty is 0 in arithmetic, "" with `&` and FALSE in
logic; an operation that would be an error yields empty (NULL).
"""

from typing import NamedTuple

from exprparse import CompileError


class Val(NamedTuple):
    sql: str
    typ: str  # int, num, text, bool, date, null
    nn: bool = False  # known never to be empty


def lit(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


def ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


NULL = Val("NULL", "null")


def to_num(v: Val) -> Val:
    """Coerce for arithmetic: empty is 0, text that looks like a number converts, TRUE is 1."""
    if v.typ in ("int", "num"):
        return v if v.nn else Val(f"COALESCE({v.sql}, 0)", v.typ, True)
    if v.typ == "text":
        return Val(
            f"(CASE WHEN {v.sql} IS NULL THEN 0 ELSE TRY_CAST({v.sql} AS DOUBLE) END)", "num"
        )
    if v.typ == "bool":
        return Val(f"(CASE WHEN COALESCE({v.sql}, FALSE) THEN 1 ELSE 0 END)", "int", True)
    if v.typ == "null":
        return Val("0", "int", True)
    raise CompileError("E_TYPE", f"a {v.typ} cannot be used in arithmetic")


def to_text(v: Val) -> Val:
    if v.typ == "text":
        return Val(f"COALESCE({v.sql}, '')", "text", True)
    if v.typ == "int":
        return Val(f"COALESCE(CAST({v.sql} AS VARCHAR), '')", "text", True)
    if v.typ == "num":
        body = (
            f"CASE WHEN {v.sql} = floor({v.sql}) THEN CAST(CAST({v.sql} AS BIGINT) AS VARCHAR) "
            f"ELSE CAST({v.sql} AS VARCHAR) END"
        )
        return Val(f"COALESCE({body}, '')", "text", True)
    if v.typ == "bool":
        return Val(
            f"(CASE WHEN {v.sql} THEN 'TRUE' WHEN NOT {v.sql} THEN 'FALSE' ELSE '' END)",
            "text",
            True,
        )
    return Val(f"COALESCE(CAST({v.sql} AS VARCHAR), '')", "text", True)


def cond(v: Val) -> str:
    """A value in a logical position: empty is FALSE."""
    if v.typ == "bool":
        return f"COALESCE({v.sql}, FALSE)"
    if v.typ in ("int", "num"):
        return f"(COALESCE({v.sql}, 0) <> 0)"
    if v.typ == "null":
        return "FALSE"
    raise CompileError("E_TYPE", f"a {v.typ} is not a condition")


def finite(sql: str) -> str:
    return f"(CASE WHEN isfinite({sql}) THEN {sql} END)"


def num_result(sql: str, nn: bool = False) -> Val:
    return Val(sql, "num", nn)


def compare(op: str, a: Val, b: Val) -> Val:
    sql_op = {"=": "IS NOT DISTINCT FROM", "<>": "IS DISTINCT FROM"}.get(op, op)
    if a.typ == "text" and b.typ == "text":
        left, right = f"lower({a.sql})", f"lower({b.sql})"
    elif {a.typ, b.typ} <= {"int", "num", "null"} or a.typ == b.typ or "null" in (a.typ, b.typ):
        left, right = a.sql, b.sql
    else:
        # Different types order as numbers < text < booleans (expression-language.md, Types).
        rank = {"int": 0, "num": 0, "date": 0, "text": 1, "bool": 2}
        ra, rb = rank[a.typ], rank[b.typ]
        const = {
            "=": ra == rb,
            "<>": ra != rb,
            "<": ra < rb,
            "<=": ra <= rb,
            ">": ra > rb,
            ">=": ra >= rb,
        }[op]
        return Val(
            f"(CASE WHEN {a.sql} IS NULL OR {b.sql} IS NULL THEN FALSE ELSE {str(const).upper()} END)",
            "bool",
            True,
        )
    if op in ("=", "<>"):
        return Val(f"({left} {sql_op} {right})", "bool", True)
    return Val(f"COALESCE({left} {op} {right}, FALSE)", "bool", True)


def binary(op: str, a: Val, b: Val) -> Val:
    if op in ("=", "<>", "<", "<=", ">", ">="):
        return compare(op, a, b)
    if op == "&":
        return Val(f"({to_text(a).sql} || {to_text(b).sql})", "text", True)
    if op in ("+", "-") and (a.typ == "date" or b.typ == "date"):
        if a.typ == "date" and b.typ == "date" and op == "-":
            return Val(f"({a.sql} - {b.sql})", "int")
        if a.typ == "date" and op in ("+", "-") and b.typ != "date":
            return Val(f"({a.sql} {op} CAST({to_num(b).sql} AS INTEGER))", "date")
        if b.typ == "date" and op == "+":
            return Val(f"({b.sql} + CAST({to_num(a).sql} AS INTEGER))", "date")
        raise CompileError("E_TYPE", "date arithmetic")
    x, y = to_num(a), to_num(b)
    typ = "int" if x.typ == "int" and y.typ == "int" and op != "^" else "num"
    if op == "/":
        return Val(f"({x.sql} / NULLIF({y.sql}, 0))", "num")
    if op == "^":
        return Val(finite(f"power({x.sql}, {y.sql})"), "num")
    return Val(f"({x.sql} {op} {y.sql})", typ, True)


def unit_interval(unit: str, n: str) -> str:
    unit = unit.lower()
    months = {"year": 12, "quarter": 3, "month": 1}
    if unit in months:
        return f"to_months(CAST(({n}) * {months[unit]} AS INTEGER))"
    if unit in ("day", "week"):
        return f"to_days(CAST(({n}) * {7 if unit == 'week' else 1} AS INTEGER))"
    raise CompileError("E_ARGUMENT", f"unknown unit {unit!r}")


def round_half_away(x: str, digits: str, mode: str) -> str:
    p = f"power(10, {digits})"
    inner = {
        "half": f"floor(abs({x}) * {p} + 0.5)",
        "up": f"ceil(abs({x}) * {p})",
        "down": f"floor(abs({x}) * {p})",
    }[mode]
    return f"(sign({x}) * {inner} / {p})"


def call(name: str, a: list[Val]) -> Val:
    n = len(a)

    def need(low: int, high: int | None = None) -> None:
        if n < low or (high if high is not None else low) < n:
            raise CompileError(
                "E_ARITY", f"{name} takes {low}{'-' + str(high) if high else ''} arguments, got {n}"
            )

    def numarg(i: int) -> str:
        return to_num(a[i]).sql

    if name == "IF":
        need(2, 3)
        other = a[2].sql if n == 3 else "NULL"
        return Val(
            f"(CASE WHEN {cond(a[0])} THEN {a[1].sql} ELSE {other} END)",
            a[1].typ if a[1].typ != "null" else (a[2].typ if n == 3 else "null"),
        )
    if name == "IFS":
        if n < 2 or n % 2:
            raise CompileError("E_ARITY", "IFS takes pairs")
        whens = " ".join(f"WHEN {cond(a[i])} THEN {a[i + 1].sql}" for i in range(0, n, 2))
        return Val(f"(CASE {whens} END)", a[1].typ)
    if name == "SWITCH":
        need(3, 99)
        pairs = n - 1 if n % 2 == 0 else n
        whens = " ".join(
            f"WHEN {compare('=', a[0], a[i]).sql} THEN {a[i + 1].sql}" for i in range(1, pairs, 2)
        )
        default = f" ELSE {a[-1].sql}" if n % 2 == 0 else ""
        return Val(f"(CASE {whens}{default} END)", a[2].typ)
    if name in ("AND", "OR", "XOR"):
        need(1, 99)
        joiner = {"AND": " AND ", "OR": " OR ", "XOR": " <> "}[name]
        return Val("(" + joiner.join(cond(v) for v in a) + ")", "bool", True)
    if name == "NOT":
        need(1)
        return Val(f"(NOT {cond(a[0])})", "bool", True)
    if name in ("COALESCE", "IFERROR", "IFNA"):
        need(2, 99 if name == "COALESCE" else 2)
        return Val(
            "COALESCE(" + ", ".join(v.sql for v in a) + ")",
            a[0].typ if a[0].typ != "null" else a[1].typ,
        )
    if name == "ISBLANK":
        need(1)
        return Val(f"({a[0].sql} IS NULL)", "bool", True)
    if name in ("ISNUMBER", "ISTEXT", "ISLOGICAL", "ISDATE"):
        need(1)
        wanted = {
            "ISNUMBER": ("int", "num"),
            "ISTEXT": ("text",),
            "ISLOGICAL": ("bool",),
            "ISDATE": ("date",),
        }[name]
        return Val(f"({a[0].sql} IS NOT NULL)" if a[0].typ in wanted else "FALSE", "bool", True)
    if name in ("ISEVEN", "ISODD"):
        need(1)
        parity = "= 0" if name == "ISEVEN" else "= 1"
        return Val(f"(abs(CAST(trunc({numarg(0)}) AS BIGINT)) % 2 {parity})", "bool", True)
    if name == "ABS":
        need(1)
        return Val(f"abs({numarg(0)})", to_num(a[0]).typ, True)
    if name == "SIGN":
        need(1)
        return Val(f"CAST(sign({numarg(0)}) AS INTEGER)", "int", True)
    if name == "SQRT":
        need(1)
        return Val(f"(CASE WHEN {numarg(0)} >= 0 THEN sqrt({numarg(0)}) END)", "num")
    if name == "POWER":
        need(2)
        return Val(finite(f"power({numarg(0)}, {numarg(1)})"), "num")
    if name == "LN":
        need(1)
        return Val(f"(CASE WHEN {numarg(0)} > 0 THEN ln({numarg(0)}) END)", "num")
    if name == "EXP":
        need(1)
        return Val(finite(f"exp({numarg(0)})"), "num")
    if name == "MOD":
        need(2)
        x, d = numarg(0), numarg(1)
        return Val(f"(CASE WHEN {d} = 0 THEN NULL ELSE {x} - {d} * floor({x} / {d}) END)", "num")
    if name == "QUOTIENT":
        need(2)
        return Val(f"trunc({numarg(0)} / NULLIF({numarg(1)}, 0))", "num")
    if name == "DIVIDE":
        need(2, 3)
        d = numarg(1)
        other = a[2].sql if n == 3 else "NULL"
        return Val(f"(CASE WHEN {d} = 0 THEN {other} ELSE {numarg(0)} / {d} END)", "num")
    if name == "INT":
        need(1)
        return Val(f"CAST(floor({numarg(0)}) AS BIGINT)", "int", True)
    if name in ("ROUND", "ROUNDUP", "ROUNDDOWN"):
        need(2)
        mode = {"ROUND": "half", "ROUNDUP": "up", "ROUNDDOWN": "down"}[name]
        return Val(round_half_away(numarg(0), numarg(1), mode), "num", True)
    if name == "TRUNC":
        need(1, 2)
        digits = numarg(1) if n == 2 else "0"
        return Val(round_half_away(numarg(0), digits, "down"), "num", True)
    if name in ("CEILING", "FLOOR"):
        need(1, 2)
        sig = numarg(1) if n == 2 else "1"
        fn = "ceil" if name == "CEILING" else "floor"
        return Val(
            f"(CASE WHEN {sig} = 0 THEN 0 ELSE {fn}({numarg(0)} / {sig}) * {sig} END)", "num"
        )
    if name == "MROUND":
        need(2)
        m = numarg(1)
        return Val(
            f"(CASE WHEN {m} = 0 THEN 0 ELSE sign({numarg(0)}) * floor(abs({numarg(0)}) / abs({m}) + 0.5) * abs({m}) END)",
            "num",
        )
    if name == "CLAMP":
        need(3)
        return Val(f"greatest({numarg(1)}, least({numarg(0)}, {numarg(2)}))", "num", True)
    if name in ("MAX", "MIN") and n >= 2:
        fn = "greatest" if name == "MAX" else "least"
        return Val(f"{fn}(" + ", ".join(v.sql for v in a) + ")", a[0].typ)
    return _text_and_dates(name, a, n, need, numarg)


def _text_and_dates(name, a, n, need, numarg) -> Val:  # type: ignore[no-untyped-def]
    text = [to_text(v).sql for v in a]
    if name == "LEN":
        need(1)
        return Val(f"CAST(length({text[0]}) AS BIGINT)", "int", True)
    if name in ("LEFT", "RIGHT"):
        need(1, 2)
        count = numarg(1) if n == 2 else "1"
        return Val(f"{name.lower()}({text[0]}, CAST({count} AS INTEGER))", "text", True)
    if name == "MID":
        need(3)
        return Val(
            f"substr({text[0]}, CAST({numarg(1)} AS INTEGER), CAST({numarg(2)} AS INTEGER))",
            "text",
            True,
        )
    if name in ("UPPER", "LOWER"):
        need(1)
        return Val(f"{name.lower()}({text[0]})", "text", True)
    if name == "TRIM":
        need(1)
        return Val(f"regexp_replace(trim({text[0]}, ' '), ' +', ' ', 'g')", "text", True)
    if name in ("CONCAT", "CONCATENATE"):
        need(1, 99)
        return Val("(" + " || ".join(text) + ")", "text", True)
    if name == "SUBSTITUTE":
        need(3)
        return Val(f"replace({text[0]}, {text[1]}, {text[2]})", "text", True)
    if name == "FIND":
        need(2, 3)
        start = numarg(2) if n == 3 else "1"
        return Val(
            f"NULLIF(instr(substr({text[1]}, CAST({start} AS INTEGER)), {text[0]}), 0) + CAST({start} AS INTEGER) - 1",
            "int",
        )
    if name == "CONTAINS":
        need(2)
        return Val(f"contains({text[0]}, {text[1]})", "bool", True)
    if name == "REPT":
        need(2)
        return Val(f"repeat({text[0]}, CAST({numarg(1)} AS INTEGER))", "text", True)
    if name in ("YEAR", "MONTH", "DAY", "QUARTER"):
        need(1)
        return Val(f"CAST({name.lower()}({a[0].sql}) AS BIGINT)", "int")
    if name == "WEEKDAY":
        need(1, 2)
        kind = numarg(1) if n == 2 else "1"
        return Val(
            f"(CASE WHEN {kind} = 2 THEN ((dayofweek({a[0].sql}) + 6) % 7) + 1 ELSE dayofweek({a[0].sql}) + 1 END)",
            "int",
        )
    if name == "EOMONTH":
        need(2)
        return Val(
            f"CAST(last_day({a[0].sql} + to_months(CAST({numarg(1)} AS INTEGER))) AS DATE)", "date"
        )
    if name == "EDATE":
        need(2)
        return Val(f"CAST({a[0].sql} + to_months(CAST({numarg(1)} AS INTEGER)) AS DATE)", "date")
    if name == "DATE":
        need(3)
        return Val(
            f"CAST(make_date(CAST({numarg(0)} AS INTEGER), 1, 1) + to_months(CAST({numarg(1)} AS INTEGER) - 1)"
            f" + to_days(CAST({numarg(2)} AS INTEGER) - 1) AS DATE)",
            "date",
        )
    if name == "DAYS":
        need(2)
        return Val(f"({a[0].sql} - {a[1].sql})", "int")
    if name == "DATEDIF":
        need(3)
        unit = a[2].sql.upper()
        s_, e_ = a[0].sql, a[1].sql
        if unit == "'D'":
            body = f"({e_} - {s_})"
        elif unit in ("'M'", "'Y'"):
            # DuckDB's date_sub counts Jan 31 -> Feb 28 as one month; Excel does not (the day
            # of month must be reached): so whole months are computed from the parts.
            months = f"((year({e_}) - year({s_})) * 12 + month({e_}) - month({s_}) - CASE WHEN day({e_}) < day({s_}) THEN 1 ELSE 0 END)"
            body = months if unit == "'M'" else f"CAST(floor({months} / 12.0) AS BIGINT)"
        else:
            raise CompileError("E_ARGUMENT", "DATEDIF unit must be the text Y, M or D")
        return Val(f"(CASE WHEN {e_} >= {s_} THEN {body} END)", "int")
    if name == "TONUMBER":
        need(1)
        return Val(f"TRY_CAST({a[0].sql} AS DOUBLE)", "num")
    if name == "TOTEXT":
        need(1)
        return to_text(a[0])
    raise CompileError("E_NAME", f"unknown function {name}")
