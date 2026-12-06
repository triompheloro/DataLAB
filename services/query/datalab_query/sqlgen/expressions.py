# SPDX-License-Identifier: AGPL-3.0-or-later
"""Plan expressions turned into DuckDB expressions (WP-M2-06, FR-EXPR-004, FR-EXPR-006).

The one generator of the expression language. A value of the plan is a DuckDB expression object,
never text: a literal is a constant, a column name is a column reference, a call is a function of
a fixed list (the closed set of `planner.plan.CallOp`). Nothing the caller sent is interpolated
into SQL (NFR-SEC-008).

Evaluation is staged: the calls of one height (one more than the highest of their arguments) are
computed together as columns of the relation, and the calls above read those columns. An
expression therefore costs its size and no more, however an operation uses its arguments twice.

Failures. Datasets have no error values: an operation that would be an error in a sheet gives
the empty value and is counted (expression-language.md, "Errors in datasets"). Beside its value,
every call that can fail has one boolean column per kind of failure (`division_by_zero`,
`invalid_conversion`, `domain`, `overflow`, `not_available`, `missing_attribute`); a call whose
argument failed fails with the same kinds and is empty. `IFERROR` and `IFNA` read these columns;
`count_warnings` counts the rows that have one. An empty value that is in the data is not a
failure.
"""

import datetime
import decimal
import math
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, Final

import duckdb
from datalab_common.errors import PermissionDeniedError, ValidationFailedError
from duckdb import (
    CaseExpression,
    CoalesceOperator,
    ColumnExpression,
    ConstantExpression,
    Expression,
    FunctionExpression,
    SQLExpression,
    StarExpression,
)

from datalab_query.planner.plan import (
    MAX_PLAN_NODES,
    And,
    Call,
    Column,
    Compare,
    IsNull,
    Literal,
    Not,
    Or,
)
from datalab_query.planner.plan import Expression as PlanExpression

# The kinds of failure, and what each warning says (a stable code for the consumer).
DIVISION_BY_ZERO: Final = "division_by_zero"
INVALID_CONVERSION: Final = "invalid_conversion"
DOMAIN: Final = "domain"
OVERFLOW: Final = "overflow"
NOT_AVAILABLE: Final = "not_available"
MISSING_ATTRIBUTE: Final = "missing_attribute"
KINDS: Final = (
    DIVISION_BY_ZERO,
    INVALID_CONVERSION,
    DOMAIN,
    OVERFLOW,
    NOT_AVAILABLE,
    MISSING_ATTRIBUTE,
)

_INT_MAX: Final = 9223372036854775807
_FACTORIALS: Final = tuple(float(math.factorial(n)) for n in range(171))


@dataclass(frozen=True)
class UserFacts:
    """What USEREMAIL, USERGROUPS, USERATTRIBUTE and USERINGROUP read: values of the security
    context the API service passed with the query, never anything of the plan."""

    email: str | None = None
    groups: tuple[str, ...] = ()
    attributes: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class QueryWarning:
    """A count of rows where an operation failed: `code` is one of `KINDS`."""

    code: str
    rows: int


@dataclass(frozen=True)
class Compiled:
    """An expression staged on a relation: its value, and its failure columns by kind."""

    value: Expression
    failures: Mapping[str, Expression]


# --- Small builders -------------------------------------------------------------------------


def named_column(name: str) -> Expression:
    """A column of the input, by its name, whatever the name is. The engine reads a plain name as
    a path (`a.b` is a field of `a`, `*` is every column), so the name is quoted as an identifier
    (quotes doubled) and is then one name and nothing else."""
    if "\x00" in name:
        raise ValidationFailedError("a column name cannot hold a NUL character")
    return SQLExpression('"' + name.replace('"', '""') + '"')


def _fn(name: str, *args: Expression) -> Expression:
    return FunctionExpression(name, *args)


def _const(value: Any) -> Expression:
    return ConstantExpression(value)


_TRUE: Final = _const(True)
_FALSE: Final = _const(False)
_NULL: Final = _const(None)


def _or(*parts: Expression) -> Expression:
    result = parts[0]
    for part in parts[1:]:
        result = result | part
    return result


def _and(*parts: Expression) -> Expression:
    result = parts[0]
    for part in parts[1:]:
        result = result & part
    return result


def _case(*branches: tuple[Expression, Expression], otherwise: Expression) -> Expression:
    """CASE WHEN first THEN ... ELSE otherwise END."""
    (head_condition, head_value), *rest = branches
    case = CaseExpression(head_condition, head_value)
    for condition, value in rest:
        case = case.when(condition, value)
    return case.otherwise(otherwise)


def _yes(condition: Expression) -> Expression:
    """A boolean that is never empty: an empty condition is false."""
    return CoalesceOperator(condition, _FALSE)


def _zero(type_name: str) -> Expression:
    return _const(0.0 if type_name == "number" else 0)


def _num(value: Expression, type_name: str) -> Expression:
    """Empty is zero in arithmetic (expression-language.md, "Types")."""
    return CoalesceOperator(value, _zero(type_name))


# --- Staged values ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Val:
    """A value of a plan node as the next level reads it."""

    v: Expression
    failures: Mapping[str, Expression] = field(default_factory=dict)

    def any_failure(self) -> Expression | None:
        found = list(self.failures.values())
        return _or(*found) if found else None


def _merge(values: Iterable[_Val]) -> dict[str, Expression]:
    merged: dict[str, Expression] = {}
    for value in values:
        for kind, flag in value.failures.items():
            merged[kind] = flag if kind not in merged else merged[kind] | flag
    return merged


def _any(flags: Mapping[str, Expression]) -> Expression | None:
    return _or(*flags.values()) if flags else None


# An operation: the value computed when its operands are fine, and the failures of its own, each
# a condition on the operands; the value is only read where there is no failure.
Own = list[tuple[str, Expression]]
Plain = Callable[["_Context", Call, list[_Val]], tuple[Expression, Own]]
Control = Callable[["_Context", Call, list[_Val]], _Val]


@dataclass
class _Context:
    user: UserFacts | None
    # The facts a rule reads, when the expression is used as a security rule.


def _need_user(context: _Context) -> UserFacts:
    if context.user is None:
        # Deny by default: without a security context, a user function has nothing to read.
        raise PermissionDeniedError("a user function was used without a security context")
    return context.user


def _values(args: list[_Val]) -> list[Expression]:
    return [a.v for a in args]


# --- Operations ------------------------------------------------------------------------------


def _isfinite(value: Expression) -> Expression:
    return _yes(_fn("isfinite", value))


def _add_sub_mul(op: str) -> Plain:
    def build(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
        a, b = (_num(arg.v, call.type) for arg in args)
        raw = {"add": a + b, "sub": a - b, "mul": a * b}[op]
        if call.type == "number":
            return raw, [(OVERFLOW, ~_isfinite(raw))]
        tried = _fn("dl_try", raw)
        return tried, [(OVERFLOW, tried.isnull())]

    return build


def _div(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    a, b = (_num(arg.v, "number") for arg in args)
    safe = _case((b == 0, _NULL), otherwise=a / b)
    return safe, [(DIVISION_BY_ZERO, b == 0), (OVERFLOW, ~_isfinite(safe) & (b != 0))]


def _pow(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    a, b = (_num(arg.v, "number") for arg in args)
    zero_zero = (a == 0) & (b == 0)
    zero_negative = (a == 0) & (b < 0)
    bad_root = (a < 0) & (b != _fn("floor", b))
    invalid = _or(zero_zero, bad_root)
    safe = _case((invalid | zero_negative, _NULL), otherwise=_fn("pow", a, b))
    return safe, [
        (DOMAIN, invalid),
        (DIVISION_BY_ZERO, zero_negative),
        (OVERFLOW, ~_isfinite(safe) & ~(invalid | zero_negative)),
    ]


def _neg(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    a = _num(args[0].v, call.type)
    if call.type == "integer":
        tried = _fn("dl_try", -a)
        return tried, [(OVERFLOW, tried.isnull())]
    return -a, []


def _pos(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    return _num(args[0].v, call.type), []


def _ordered(op: str, a: Expression, b: Expression) -> Expression:
    comparison = {"lt": a < b, "le": a <= b, "gt": a > b, "ge": a >= b}[op]
    return _yes(comparison)


def _compare(op: str) -> Plain:
    def build(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
        a, b = args[0].v, args[1].v
        of = call.of or ""
        if "," in of:
            # Values of different types order as numbers < text < booleans, and are never equal.
            rank = {"integer": 0, "number": 0, "decimal": 0, "text": 1, "boolean": 2}
            if any(side not in rank for side in of.split(",")):
                raise ValidationFailedError(f"the comparison of {of} is not generated")
            left, right = (rank[side] for side in of.split(","))
            both = a.isnotnull() & b.isnotnull()
            if op == "eq":
                return a.isnull() & b.isnull(), []
            if op == "ne":
                return ~(a.isnull() & b.isnull()), []
            holds = {
                "lt": left < right,
                "le": left <= right,
                "gt": left > right,
                "ge": left >= right,
            }
            return (both if holds[op] else _FALSE), []
        if of == "text":
            # Case-insensitive (Excel); the empty text equals the empty value.
            if op in ("eq", "ne"):
                same = CoalesceOperator(_fn("lower", a), _const("")) == CoalesceOperator(
                    _fn("lower", b), _const("")
                )
                return (same if op == "eq" else ~same), []
            return _ordered(op, _fn("lower", a), _fn("lower", b)), []
        if op in ("eq", "ne"):
            # Empty equals only empty.
            same = _case((a.isnull() | b.isnull(), a.isnull() & b.isnull()), otherwise=_yes(a == b))
            return (same if op == "eq" else ~same), []
        return _ordered(op, a, b), []

    return build


def _concat(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    a, b = (CoalesceOperator(arg.v, _const("")) for arg in args)
    return _fn("concat", a, b), []


# Conversions: (from, to) -> (value, own failures) over the operand.


Converter = Callable[[Expression], tuple[Expression, Own]]


def _same(x: Expression) -> tuple[Expression, Own]:
    return x, []


def _to_double(x: Expression) -> tuple[Expression, Own]:
    return x.cast("DOUBLE"), []


def _text_to_number(x: Expression) -> tuple[Expression, Own]:
    parsed = _fn("dl_text_number", x)
    finite = _isfinite(parsed)
    return _case((~finite, _NULL), otherwise=parsed), [
        (INVALID_CONVERSION, x.isnotnull() & parsed.isnull()),
        (OVERFLOW, parsed.isnotnull() & ~finite),
    ]


def _boolean_to(one: Expression, zero: Expression) -> Converter:
    def convert(x: Expression) -> tuple[Expression, Own]:
        return _case((x.isnull(), _NULL), (x, one), otherwise=zero), []

    return convert


def _text_to_integer(x: Expression) -> tuple[Expression, Own]:
    exact_text = _fn("dl_text_integer", x)
    as_number = _fn("dl_text_number", x)
    integral = (
        as_number.isnotnull()
        & _isfinite(as_number)
        & (as_number == _fn("trunc", as_number))
        & (as_number >= -9223372036854775808.0)
        & (as_number < 9223372036854775808.0)
    )
    value = _case(
        (exact_text.isnotnull(), exact_text),
        (integral, _fn("trunc", as_number).cast("BIGINT")),
        otherwise=_NULL,
    )
    # Digits that are a whole number too large for 64 bits are an overflow, not bad text.
    too_large = _yes(_fn("regexp_full_match", x, _const(r"[ ]*[+-]?[0-9]+[ ]*"))) & value.isnull()
    whole_text = (
        _fn("dl_text_number", x).isnotnull()
        & _isfinite(as_number)
        & (as_number == _fn("trunc", as_number))
    )
    big = x.isnotnull() & value.isnull() & (too_large | _yes(whole_text))
    return value, [
        (INVALID_CONVERSION, x.isnotnull() & value.isnull() & ~big),
        (OVERFLOW, big),
    ]


def _whole_to_integer(inside: Callable[[Expression], Expression]) -> Converter:
    """A number or a decimal that is whole and fits in 64 bits."""

    def convert(x: Expression) -> tuple[Expression, Own]:
        whole = _yes(x == _fn("trunc", x))
        fits = inside(x)
        value = _case((whole & fits, _fn("trunc", x).cast("BIGINT")), otherwise=_NULL)
        return value, [
            (INVALID_CONVERSION, x.isnotnull() & ~whole),
            (OVERFLOW, x.isnotnull() & whole & ~fits),
        ]

    return convert


def _double_fits(x: Expression) -> Expression:
    # 2^63 is a double; the largest integer is just below it.
    return _yes((x >= -9223372036854775808.0) & (x < 9223372036854775808.0)) & _isfinite(x)


def _decimal_fits(x: Expression) -> Expression:
    return _yes(_fn("abs", x) <= _INT_MAX)


def _to_boolean_if_not_zero(x: Expression) -> tuple[Expression, Own]:
    return x != 0, []


def _text_to_boolean(x: Expression) -> tuple[Expression, Own]:
    word = _fn("lower", _fn("trim", x))
    value = _case(
        (word == _const("true"), _TRUE), (word == _const("false"), _FALSE), otherwise=_NULL
    )
    return value, [(INVALID_CONVERSION, x.isnotnull() & value.isnull())]


def _to_varchar(x: Expression) -> tuple[Expression, Own]:
    return x.cast("VARCHAR"), []


def _number_to_text(x: Expression) -> tuple[Expression, Own]:
    # A value that is not finite (it can only come from the data) has no text.
    return _case((~_isfinite(x), _NULL), otherwise=_fn("dl_number_text", x)), [
        (OVERFLOW, x.isnotnull() & ~_isfinite(x))
    ]


def _text_to(macro: str) -> Converter:
    def convert(x: Expression) -> tuple[Expression, Own]:
        parsed = _fn(macro, x)
        return parsed, [(INVALID_CONVERSION, x.isnotnull() & parsed.isnull())]

    return convert


def _date_serial(x: Expression) -> tuple[Expression, Own]:
    return (x - _const(_EPOCH)).cast("DOUBLE"), []


def _datetime_serial(x: Expression) -> tuple[Expression, Own]:
    return _fn("epoch", x) / 86400.0 + 25569.0, []


def _datetime_to_date(x: Expression) -> tuple[Expression, Own]:
    return _fn("timezone", _const("UTC"), x).cast("DATE"), []


def _date_to_datetime(x: Expression) -> tuple[Expression, Own]:
    return _fn("timezone", _const("UTC"), x.cast("TIMESTAMP")), []


# (type of the operand, type of the result) -> the conversion.
_CONVERSIONS: Final[dict[tuple[str, str], Converter]] = {
    ("integer", "number"): _to_double,
    ("decimal", "number"): _to_double,
    ("number", "number"): _same,
    ("boolean", "number"): _boolean_to(_const(1.0), _const(0.0)),
    ("text", "number"): _text_to_number,
    ("date", "number"): _date_serial,
    ("datetime", "number"): _datetime_serial,
    ("integer", "integer"): _same,
    ("boolean", "integer"): _boolean_to(_const(1), _const(0)),
    ("text", "integer"): _text_to_integer,
    ("number", "integer"): _whole_to_integer(_double_fits),
    ("decimal", "integer"): _whole_to_integer(_decimal_fits),
    ("integer", "boolean"): _to_boolean_if_not_zero,
    ("number", "boolean"): _to_boolean_if_not_zero,
    ("decimal", "boolean"): _to_boolean_if_not_zero,
    ("text", "boolean"): _text_to_boolean,
    ("text", "text"): _same,
    ("integer", "text"): _to_varchar,
    ("decimal", "text"): _to_varchar,
    ("number", "text"): _number_to_text,
    ("boolean", "text"): _boolean_to(_const("TRUE"), _const("FALSE")),
    ("date", "text"): _to_varchar,
    ("date", "date"): _same,
    ("text", "date"): _text_to("dl_text_date"),
    ("datetime", "date"): _datetime_to_date,
    ("datetime", "datetime"): _same,
    ("date", "datetime"): _date_to_datetime,
    ("text", "datetime"): _text_to("dl_text_datetime"),
}


def _convert(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    key = (call.of or "", call.type)
    converter = _CONVERSIONS.get(key)
    if converter is None:
        raise ValidationFailedError(f"the conversion {key[0]} to {key[1]} is not generated")
    return converter(args[0].v)


def _trunc_int(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    x = args[0].v
    if call.of == "number":
        inside = _double_fits(x)
    else:
        inside = _yes(_fn("abs", x) <= _INT_MAX)
    value = _case((inside, _fn("trunc", x).cast("BIGINT")), otherwise=_NULL)
    return value, [(OVERFLOW, x.isnotnull() & ~inside)]


def _numbervalue(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    text, dsep, gsep = (arg.v for arg in args)
    parsed = _fn("dl_numbervalue", text, dsep, gsep)
    finite = _isfinite(parsed)
    return _case((~finite, _NULL), otherwise=parsed), [
        (
            INVALID_CONVERSION,
            text.isnotnull() & dsep.isnotnull() & gsep.isnotnull() & parsed.isnull(),
        ),
        (OVERFLOW, parsed.isnotnull() & ~finite),
    ]


# Logic.


def _boolean(value: Expression) -> Expression:
    return _yes(value)


def _and_op(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    return _and(*(_boolean(a.v) for a in args)), []


def _or_op(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    return _or(*(_boolean(a.v) for a in args)), []


def _xor_op(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    total = _const(0)
    for arg in args:
        total = total + _case((_boolean(arg.v), _const(1)), otherwise=_const(0))
    return (total % 2) == 1, []


def _not_op(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    return ~_boolean(args[0].v), []


# Control: the branches that are not taken do not fail the call.


def _if(context: _Context, call: Call, args: list[_Val]) -> _Val:
    condition, then, otherwise = args
    taken = _boolean(condition.v)
    failed = condition.any_failure()
    pick = _case((taken, then.v), otherwise=otherwise.v)
    value = _case((failed, _NULL), otherwise=pick) if failed is not None else pick
    kinds = set(condition.failures) | set(then.failures) | set(otherwise.failures)
    flags: dict[str, Expression] = {}
    for kind in kinds:
        branch = _case(
            (taken, then.failures.get(kind, _FALSE)), otherwise=otherwise.failures.get(kind, _FALSE)
        )
        if failed is not None:
            branch = _case((failed, _FALSE), otherwise=branch)
        flags[kind] = _yes(condition.failures.get(kind, _FALSE) | branch)
    return _Val(value, flags)


def _iferror(context: _Context, call: Call, args: list[_Val]) -> _Val:
    value, otherwise = args
    failed = value.any_failure()
    if failed is None:
        return _Val(value.v)
    return _Val(
        _case((failed, otherwise.v), otherwise=value.v),
        {kind: _yes(failed & flag) for kind, flag in otherwise.failures.items()},
    )


def _ifna(context: _Context, call: Call, args: list[_Val]) -> _Val:
    value, otherwise = args
    missing = value.failures.get(NOT_AVAILABLE)
    if missing is None:
        return value
    others = {k: f for k, f in value.failures.items() if k != NOT_AVAILABLE}
    other_failure = _any(others)
    branches = [(missing, otherwise.v)]
    if other_failure is not None:
        branches.append((other_failure, _NULL))
    flags: dict[str, Expression] = {}
    for kind in set(others) | set(otherwise.failures):
        flags[kind] = _yes(
            others.get(kind, _FALSE) | (missing & otherwise.failures.get(kind, _FALSE))
        )
    return _Val(_case(*branches, otherwise=value.v), flags)


def _sequence(
    steps: list[tuple[_Val, Expression | None, Expression | None]], tail: str | None
) -> _Val:
    """Steps evaluated in order, as one flat CASE. A step is a value, the condition under which
    it is read at all (None: always) and the condition under which its value is the result of the
    call (None: never). A step that failed where it is read stops the evaluation: the call is
    empty and carries the failures of that step, and of no other. After the last step the call
    fails with `tail`, when there is one."""
    kinds: set[str] = set() if tail is None else {tail}
    for step, _, _ in steps:
        kinds |= set(step.failures)
    value_branches: list[tuple[Expression, Expression]] = []
    flag_branches: dict[str, list[tuple[Expression, Expression]]] = {k: [] for k in kinds}
    for step, read, stops in steps:
        failed = step.any_failure()
        if failed is not None:
            failed = failed if read is None else read & failed
            value_branches.append((failed, _NULL))
            for kind in kinds:
                flag_branches[kind].append((failed, step.failures.get(kind, _FALSE)))
        if stops is not None:
            value_branches.append((stops, step.v))
            for kind in kinds:
                flag_branches[kind].append((stops, _FALSE))
    return _Val(
        _case(*value_branches, otherwise=_NULL),
        {
            kind: _yes(_case(*branches, otherwise=_TRUE if kind == tail else _FALSE))
            for kind, branches in flag_branches.items()
        },
    )


def _coalesce(context: _Context, call: Call, args: list[_Val]) -> _Val:
    """The first argument that is not empty. An argument that failed is the failure of the call:
    the ones after it are not read."""
    return _sequence([(arg, None, arg.v.isnotnull()) for arg in args], None)


def _ifs(context: _Context, call: Call, args: list[_Val]) -> _Val:
    """Pairs of condition and value; the first true condition gives its value. None true is the
    failure `not_available`, as #N/A in a sheet. A condition that failed fails the call; the
    failures of a value are the call's only where it is the one given."""
    steps: list[tuple[_Val, Expression | None, Expression | None]] = []
    for at in range(0, len(args), 2):
        condition, value = args[at], args[at + 1]
        taken = _boolean(condition.v)
        steps.append((condition, None, None))
        steps.append((value, taken, taken))
    return _sequence(steps, NOT_AVAILABLE)


def _na(context: _Context, call: Call, args: list[_Val]) -> _Val:
    return _Val(_NULL, {NOT_AVAILABLE: _TRUE})


def _is_blank(context: _Context, call: Call, args: list[_Val]) -> _Val:
    failed = args[0].any_failure()
    blank = args[0].v.isnull()
    return _Val(blank if failed is None else blank & ~failed)


def _has_value(context: _Context, call: Call, args: list[_Val]) -> _Val:
    return _Val(args[0].v.isnotnull())


def _is_error(context: _Context, call: Call, args: list[_Val]) -> _Val:
    failed = args[0].any_failure()
    return _Val(_FALSE if failed is None else failed)


def _is_na(context: _Context, call: Call, args: list[_Val]) -> _Val:
    return _Val(args[0].failures.get(NOT_AVAILABLE, _FALSE))


def _type_code(context: _Context, call: Call, args: list[_Val]) -> _Val:
    code = {"text": 2, "boolean": 4}.get(call.of or "", 1)
    failed = args[0].any_failure()
    value = _const(code) if failed is None else _case((failed, _const(16)), otherwise=_const(code))
    return _Val(value)


def _is_even(parity: int) -> Plain:
    def build(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
        x = _num(args[0].v, call.of or "number")
        if call.of == "integer":
            remainder = x % 2
            return (remainder == 0) if parity == 0 else (remainder != 0), []
        if call.of == "decimal":
            remainder = _fn("trunc", x).cast("HUGEINT") % 2
            return (remainder == 0) if parity == 0 else (remainder != 0), []
        remainder = _fn("trunc", x) % 2
        value = (remainder == 0) if parity == 0 else (remainder != 0)
        return _case((~_isfinite(x), _NULL), otherwise=value), [(OVERFLOW, ~_isfinite(x))]

    return build


# Math.


def _first(args: list[_Val], type_name: str = "number") -> Expression:
    return _num(args[0].v, type_name)


def _guarded(domain: Expression, value: Expression) -> Expression:
    return _case((domain, _NULL), otherwise=value)


def _abs(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    x = _first(args, call.type)
    if call.type == "integer":
        tried = _fn("dl_try", _fn("abs", x))
        return tried, [(OVERFLOW, tried.isnull())]
    return _fn("abs", x), []


def _sign(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    x = _first(args, call.of or "number")
    return _case((x > 0, _const(1)), (x < 0, _const(-1)), otherwise=_const(0)), []


def _sqrt(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    x = _first(args)
    return _guarded(x < 0, _fn("sqrt", x)), [(DOMAIN, x < 0)]


def _simple(name: str, domain: Callable[[Expression], Expression] | None = None) -> Plain:
    def build(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
        x = _first(args)
        if domain is None:
            return _fn(name, x), []
        outside = domain(x)
        return _guarded(outside, _fn(name, x)), [(DOMAIN, outside)]

    return build


def _log(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    n, base = (_num(arg.v, "number") for arg in args)
    outside = _or(n <= 0, base <= 0)
    one = base == 1
    value = _case(
        (base == 10, _fn("log10", n)),
        (base == 2, _fn("log2", n)),
        otherwise=_fn("ln", n) / _fn("ln", base),
    )
    return _guarded(outside | one, value), [
        (DOMAIN, outside),
        (DIVISION_BY_ZERO, ~outside & one),
    ]


def _atan2(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    x, y = (_num(arg.v, "number") for arg in args)
    both_zero = (x == 0) & (y == 0)
    return _guarded(both_zero, _fn("atan2", y, x)), [(DIVISION_BY_ZERO, both_zero)]


def _int(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    return _fn("floor", _first(args)), []


def _fact(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    x = _first(args)
    outside = (x < 0) | ~_isfinite(x)
    too_big = ~outside & (x >= 171)
    index = _fn("trunc", x).cast("BIGINT") + 1
    value = _guarded(outside | too_big, _fn("list_extract", _const(list(_FACTORIALS)), index))
    return value, [(DOMAIN, outside), (OVERFLOW, too_big)]


def _divide(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    n, d = (_num(arg.v, "number") for arg in args[:2])
    otherwise = args[2].v
    value = _case((d == 0, otherwise), otherwise=n / d)
    return value, [(OVERFLOW, ~_isfinite(value) & value.isnotnull())]


def _divide_control(context: _Context, call: Call, args: list[_Val]) -> _Val:
    # DIVIDE is the division that does not warn: a zero divisor gives the third argument, or
    # empty. A failure of the third argument is the failure of the call only where it is used.
    n, d, otherwise = args
    zero = _num(d.v, "number") == 0
    quotient = _num(n.v, "number") / _num(d.v, "number")
    flags_in = _merge([n, d])
    failed = _any(flags_in)
    value = _case((zero, otherwise.v), otherwise=quotient)
    if failed is not None:
        value = _case((failed, _NULL), otherwise=value)
    flags: dict[str, Expression] = dict(flags_in)
    for kind, flag in otherwise.failures.items():
        used = zero if failed is None else (zero & ~failed)
        flags[kind] = _yes(flags.get(kind, _FALSE) | (used & flag))
    overflow = ~zero & ~_isfinite(quotient)
    if failed is not None:
        overflow = overflow & ~failed
    flags[OVERFLOW] = _yes(flags.get(OVERFLOW, _FALSE) | overflow)
    value = _case((overflow, _NULL), otherwise=value)
    return _Val(value, flags)


def _mod(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    n, d = (_num(arg.v, call.type) for arg in args)
    remainder = n % d
    # The result has the sign of the divisor (Excel): a remainder of the other sign is moved.
    shifted = _case(
        ((remainder != 0) & ((remainder < 0) != (d < 0)), remainder + d), otherwise=remainder
    )
    safe = _case((d == 0, _NULL), otherwise=shifted)
    if call.type == "integer":
        # Whatever the dividend, the remainder of a division by -1 is 0 (the engine overflows on
        # the smallest integer).
        safe = _case((d == -1, _const(0)), otherwise=safe)
        tried = _fn("dl_try", safe)
        return tried, [(DIVISION_BY_ZERO, d == 0), (OVERFLOW, tried.isnull() & (d != 0))]
    return safe, [(DIVISION_BY_ZERO, d == 0)]


def _quotient(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    n, d = (_num(arg.v, call.of or "number") for arg in args)
    if call.of == "integer":
        tried = _fn("dl_try", _case((d == 0, _NULL), otherwise=n // d))
        return tried, [(DIVISION_BY_ZERO, d == 0), (OVERFLOW, tried.isnull() & (d != 0))]
    ratio = _sig15(n / _case((d == 0, _NULL), otherwise=d))
    inside = _double_fits(_fn("trunc", ratio))
    value = _case((d == 0, _NULL), (inside, _fn("trunc", ratio).cast("BIGINT")), otherwise=_NULL)
    return value, [(DIVISION_BY_ZERO, d == 0), (OVERFLOW, (d != 0) & ~inside)]


def _sig15(value: Expression) -> Expression:
    """The double nearest to the 15 significant digits of `value`: the decimal pre-step."""
    return _case(
        (~_isfinite(value), value),
        (value == 0, value),
        otherwise=_fn("printf", _const("%.14e"), value).cast("DOUBLE"),
    )


def _rounding(mode: str) -> Plain:
    def build(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
        x = _num(args[0].v, call.type)
        # Rounding at 400 digits or more changes no double, and at -400 or fewer leaves nothing (or
        # overflows): the digits are kept in that range, so that negating them cannot overflow.
        digits = _fn(
            "least",
            _fn("greatest", CoalesceOperator(args[1].v, _const(0)), _const(-400)),
            _const(400),
        )
        if call.type == "number":
            rounded = _fn("dl_round_double", x, digits, _const(mode))
            return _case((~_isfinite(x), _NULL), otherwise=rounded), [(OVERFLOW, ~_isfinite(x))]
        if call.type == "integer":
            return _round_integer(x, digits, mode)
        return _round_decimal(x, digits, mode, call.args[1])

    return build


def _round_integer(x: Expression, digits: Expression, mode: str) -> tuple[Expression, Own]:
    # A whole number is its own rounding at zero or more digits; at fewer, by 10^(-digits).
    unit = _fn("power", _const(10.0), _fn("least", -digits, _const(37))).cast("HUGEINT")
    magnitude = _fn("abs", x.cast("HUGEINT"))
    quotient = magnitude // unit
    remainder = magnitude % unit
    step = {
        "half": _case((remainder * 2 >= unit, _const(1)), otherwise=_const(0)),
        "up": _case((remainder > 0, _const(1)), otherwise=_const(0)),
        "down": _const(0),
    }[mode]
    scaled = (quotient + step) * unit
    signed = _case((x < 0, -scaled), otherwise=scaled)
    in_range = _yes((signed >= -_INT_MAX - 1) & (signed <= _INT_MAX))
    value = _case((digits >= 0, x), (in_range, signed.cast("BIGINT")), otherwise=_NULL)
    return value, [(OVERFLOW, (digits < 0) & ~in_range)]


def _round_decimal(
    x: Expression, digits: Expression, mode: str, digits_plan: PlanExpression
) -> tuple[Expression, Own]:
    # The engine's decimal rounding is exact and half away from zero. The other two modes move the
    # decimal point by a constant: the digits must then be written in the expression.
    if not isinstance(digits_plan, Literal) or not isinstance(digits_plan.value, int):
        raise ValidationFailedError(
            "the digits of a decimal must be a number written in the expression"
        )
    count = int(digits_plan.value)
    if abs(count) > 30:
        raise ValidationFailedError("a decimal cannot be rounded at more than 30 digits")
    if mode == "half":
        return _fn("round", x, _const(count)), []
    scale = _const(decimal.Decimal(10) ** count if count >= 0 else decimal.Decimal(1).scaleb(count))
    unit = _const(
        decimal.Decimal(1).scaleb(-count) if count >= 0 else decimal.Decimal(10) ** -count
    )
    moved = _fn("dl_try", x * scale)
    if mode == "down":
        whole = _fn("trunc", moved)
    else:
        whole = _case((moved < 0, _fn("floor", moved)), otherwise=_fn("ceil", moved))
    value = _fn("dl_try", whole * unit)
    return value, [(OVERFLOW, x.isnotnull() & value.isnull())]


def _mround(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    n, m = (_num(arg.v, call.type) for arg in args)
    if call.type == "integer":
        return _round_to_multiple_integer(n, m)
    mismatch = _or((n > 0) & (m < 0), (n < 0) & (m > 0))
    ratio = _sig15(n / _case((m == 0, _NULL), otherwise=m))
    value = _case(
        (m == 0, _const(0.0)),
        (mismatch, _NULL),
        otherwise=_sig15(_fn("round", ratio) * m),
    )
    return value, [(DOMAIN, mismatch & (m != 0))]


def _round_to_multiple_integer(n: Expression, m: Expression) -> tuple[Expression, Own]:
    mismatch = _or((n > 0) & (m < 0), (n < 0) & (m > 0))
    unit = _fn("abs", m.cast("HUGEINT"))
    safe = _case((unit == 0, _const(1)), otherwise=unit)
    magnitude = _fn("abs", n.cast("HUGEINT"))
    # Half is rounded away from zero.
    stepped = (
        magnitude // safe + _case(((magnitude % safe) * 2 >= safe, _const(1)), otherwise=_const(0))
    ) * safe
    signed = _case((n < 0, -stepped), otherwise=stepped)
    in_range = _yes((signed >= -_INT_MAX - 1) & (signed <= _INT_MAX))
    value = _case(
        (m == 0, _const(0)), (mismatch, _NULL), (in_range, signed.cast("BIGINT")), otherwise=_NULL
    )
    return value, [(DOMAIN, mismatch & (m != 0)), (OVERFLOW, ~mismatch & (m != 0) & ~in_range)]


def _ceiling_floor(ceiling: bool) -> Plain:
    def build(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
        n, s = (_num(arg.v, call.type) for arg in args)
        mismatch = (n > 0) & (s < 0)
        zero = s == 0
        if call.type == "integer":
            steps = _integer_steps(n, s, ceiling)
            product = steps * _case((zero, _const(1)), otherwise=s.cast("HUGEINT"))
            in_range = _yes((product >= -_INT_MAX - 1) & (product <= _INT_MAX))
            value = _case(
                (zero, _const(0) if ceiling else _NULL),
                (mismatch, _NULL),
                (in_range, product.cast("BIGINT")),
                otherwise=_NULL,
            )
            overflow = ~zero & ~mismatch & ~in_range
        else:
            # The ratio is cut at 15 digits first, so that 0.6 / 0.2 is 3 and not
            # 2.9999999999999996; the same cut is made on the product.
            ratio = _sig15(n / _case((zero, _NULL), otherwise=s))
            steps = _fn("ceil" if ceiling else "floor", ratio)
            value = _case(
                (zero, _const(0.0) if ceiling else _NULL),
                (mismatch, _NULL),
                otherwise=_sig15(steps * s),
            )
            overflow = ~zero & ~mismatch & ~_isfinite(value)
        own: Own = [(DOMAIN, mismatch & ~zero), (OVERFLOW, overflow)]
        if not ceiling:
            own.append((DIVISION_BY_ZERO, zero))
        return value, own

    return build


def _integer_steps(n: Expression, s: Expression, ceiling: bool) -> Expression:
    """The exact integer ceiling or floor of n / s (s is not zero where it is used)."""
    big_n = n.cast("HUGEINT")
    divisor = _case((s == 0, _const(1)), otherwise=s.cast("HUGEINT"))
    quotient = big_n // divisor
    remainder = big_n % divisor
    below = (remainder != 0) & ((remainder < 0) != (divisor < 0))
    above = (remainder != 0) & ((remainder < 0) == (divisor < 0))
    if ceiling:
        return _case((above, quotient + 1), otherwise=quotient)
    return _case((below, quotient - 1), otherwise=quotient)


def _even_odd(odd: bool) -> Plain:
    def build(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
        x = _num(args[0].v, call.type)
        if call.type == "integer":
            big = _fn("abs", x.cast("HUGEINT"))
            if odd:
                step = _case((big % 2 == 1, big), (big == 0, _const(1)), otherwise=big + 1)
            else:
                step = _case((big % 2 == 0, big), otherwise=big + 1)
            signed = _case((x < 0, -step), otherwise=step)
            in_range = _yes((signed >= -_INT_MAX - 1) & (signed <= _INT_MAX))
            return _case((in_range, signed.cast("BIGINT")), otherwise=_NULL), [
                (OVERFLOW, ~in_range)
            ]
        whole = _fn("ceil", _fn("abs", x))
        if odd:
            step = _case((whole % 2 == 1, whole), (whole == 0, _const(1.0)), otherwise=whole + 1)
        else:
            step = _case((whole % 2 == 0, whole), otherwise=whole + 1)
        value = _case((x < 0, -step), otherwise=step)
        return _case((~_isfinite(x), _NULL), otherwise=value), [(OVERFLOW, ~_isfinite(x))]

    return build


def _gcd_lcm(lcm: bool) -> Plain:
    def build(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
        numbers = [_num(arg.v, "integer") for arg in args]
        negative = _or(*(n < 0 for n in numbers))
        result = numbers[0]
        for part in numbers[1:]:
            result = _fn("lcm" if lcm else "gcd", result, part)
        tried = _fn("dl_try", _case((negative, _NULL), otherwise=result))
        return tried, [(DOMAIN, negative), (OVERFLOW, ~negative & tried.isnull())]

    return build


def _clamp(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    n, low, high = (_num(arg.v, call.type) for arg in args)
    inverted = low > high
    value = _case((inverted, _NULL), (n < low, low), (n > high, high), otherwise=n)
    return value, [(DOMAIN, inverted)]


# The current user: values of the security context (never of the plan).


def _user_email(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    return _const(_need_user(context).email), []


def _user_groups(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    return _const(",".join(sorted(_need_user(context).groups))), []


def _user_attribute(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    attributes = _need_user(context).attributes
    name = args[0].v
    branches = [(name == _const(key), _const(value)) for key, value in sorted(attributes.items())]
    found = _case(*branches, otherwise=_NULL) if branches else _NULL
    # An attribute the user does not have: empty, and counted. A rule that reads one grants
    # nothing (see `rule_predicate`).
    missing = name.isnotnull() & found.isnull() if branches else name.isnotnull()
    return found, [(MISSING_ATTRIBUTE, missing)]


def _user_in_group(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    groups = _need_user(context).groups
    if not groups:
        return _FALSE, []
    return _yes(args[0].v.isin(*(_const(group) for group in groups))), []


_PLAIN: Final[dict[str, Plain]] = {
    "add": _add_sub_mul("add"),
    "sub": _add_sub_mul("sub"),
    "mul": _add_sub_mul("mul"),
    "div": _div,
    "pow": _pow,
    "neg": _neg,
    "pos": _pos,
    "eq": _compare("eq"),
    "ne": _compare("ne"),
    "lt": _compare("lt"),
    "le": _compare("le"),
    "gt": _compare("gt"),
    "ge": _compare("ge"),
    "concat": _concat,
    "convert": _convert,
    "trunc_int": _trunc_int,
    "numbervalue": _numbervalue,
    "and": _and_op,
    "or": _or_op,
    "xor": _xor_op,
    "not": _not_op,
    "is_even": _is_even(0),
    "is_odd": _is_even(1),
    "abs": _abs,
    "sign": _sign,
    "sqrt": _sqrt,
    "exp": _simple("exp"),
    "ln": _simple("ln", lambda x: x <= 0),
    "log10": _simple("log10", lambda x: x <= 0),
    "log": _log,
    "sin": _simple("sin"),
    "cos": _simple("cos"),
    "tan": _simple("tan"),
    "asin": _simple("asin", lambda x: _fn("abs", x) > 1),
    "acos": _simple("acos", lambda x: _fn("abs", x) > 1),
    "atan": _simple("atan"),
    "atan2": _atan2,
    "degrees": _simple("degrees"),
    "radians": _simple("radians"),
    "int": _int,
    "fact": _fact,
    "mod": _mod,
    "quotient": _quotient,
    "round": _rounding("half"),
    "roundup": _rounding("up"),
    "rounddown": _rounding("down"),
    "trunc": _rounding("down"),
    "mround": _mround,
    "ceiling": _ceiling_floor(ceiling=True),
    "floor": _ceiling_floor(ceiling=False),
    "even": _even_odd(odd=False),
    "odd": _even_odd(odd=True),
    "gcd": _gcd_lcm(lcm=False),
    "lcm": _gcd_lcm(lcm=True),
    "clamp": _clamp,
    "user_email": _user_email,
    "user_groups": _user_groups,
    "user_attribute": _user_attribute,
    "user_in_group": _user_in_group,
}
_CONTROL: Final[dict[str, Control]] = {
    "if": _if,
    "ifs": _ifs,
    "iferror": _iferror,
    "ifna": _ifna,
    "coalesce": _coalesce,
    "na": _na,
    "is_blank": _is_blank,
    "has_value": _has_value,
    "is_error": _is_error,
    "is_na": _is_na,
    "type_code": _type_code,
    "divide": _divide_control,
}
_EPOCH = datetime.date(1899, 12, 30)


def _plain(context: _Context, call: Call, args: list[_Val]) -> _Val:
    build = _PLAIN[call.op]
    value, own = build(context, call, args)
    if call.type == "number":
        # No operation gives infinity or NaN: the value would be wrong, so it is empty and counted.
        own = [*own, (OVERFLOW, ~_isfinite(value) & value.isnotnull())]
    if call.type == "number":
        value = value + 0.0  # -0.0 + 0.0 is 0.0: a number has no negative zero
    inherited = _merge(args)
    inherited_any = _any(inherited)
    flags = dict(inherited)
    own_any: Expression | None = None
    for kind, condition in own:
        reached = _yes(condition) if inherited_any is None else _yes(condition) & ~inherited_any
        flags[kind] = flags[kind] | reached if kind in flags else reached
        own_any = reached if own_any is None else own_any | reached
    stop = (
        inherited_any
        if own_any is None
        else (own_any if inherited_any is None else inherited_any | own_any)
    )
    if stop is not None:
        value = _case((stop, _NULL), otherwise=value)
    return _Val(value, flags)


# --- Staging ----------------------------------------------------------------------------------


def _sticky(args: list[_Val], result: _Val) -> _Val:
    """A rule that read an attribute the user lacks must grant nothing, whatever the operations
    above it do with the failure (IFERROR, ISERROR, TYPE, ...): that failure is never cleared."""
    missing = [a.failures[MISSING_ATTRIBUTE] for a in args if MISSING_ATTRIBUTE in a.failures]
    if not missing:
        return result
    flags = dict(result.failures)
    carried = _or(*missing)
    flags[MISSING_ATTRIBUTE] = (
        _yes(flags[MISSING_ATTRIBUTE] | carried) if MISSING_ATTRIBUTE in flags else _yes(carried)
    )
    return _Val(result.v, flags)


def _check_size(root: PlanExpression) -> None:
    pending = [root]
    count = 0
    while pending:
        node = pending.pop()
        count += 1
        if count > MAX_PLAN_NODES:
            raise ValidationFailedError("the expression is too large")
        if isinstance(node, Call):
            pending.extend(node.args)


def _legacy_children(node: PlanExpression) -> tuple[PlanExpression, ...]:
    match node:
        case Compare(left=left, right=right):
            return (left, right)
        case And(operands=operands) | Or(operands=operands):
            return operands
        case Not(operand=operand) | IsNull(operand=operand):
            return (operand,)
    return ()  # pragma: no cover - the other nodes are not legacy


def _legacy(node: PlanExpression, read: Callable[[PlanExpression], _Val]) -> _Val:
    """The comparison and logic nodes of the first plan vocabulary: SQL semantics, an empty
    operand gives an empty result. They read the failures of their operands as any call does."""
    operands = [read(child) for child in _legacy_children(node)]
    flags = _merge(operands)
    a = operands[0].v
    match node:
        case Compare(op=op):
            b = operands[1].v
            value = {
                "eq": a == b,
                "ne": a != b,
                "lt": a < b,
                "le": a <= b,
                "gt": a > b,
                "ge": a >= b,
            }[op]
        case And():
            value = _and(*(o.v for o in operands))
        case Or():
            value = _or(*(o.v for o in operands))
        case Not():
            value = ~a
        case _:
            value = a.isnull()
    failed = _any(flags)
    if failed is not None:
        value = _case((failed, _NULL), otherwise=value)
    return _Val(value, flags)


class Stager:
    """Stages the expressions of one plan node over the relation they read."""

    def __init__(self, relation: duckdb.DuckDBPyRelation, user: UserFacts | None) -> None:
        self.relation = relation
        self._context = _Context(user)
        names = list(relation.columns)
        prefix = "__dl_"
        # The engine reads names without regard to case: so does the check.
        while any(name.lower().startswith(prefix) for name in names):
            prefix += "_"
        self._prefix = prefix
        self._counter = 0
        self.input_columns = names
        # The failures that reach the value of an expression: the ones `IFERROR` handled do not.
        self.failure_columns: dict[str, list[str]] = {}
        self._flag_names: dict[int, str] = {}
        self._types = self._column_types()
        self._heights: dict[int, int] = {}
        self._staged: dict[int, _Val] = {}

    def _column_types(self) -> dict[str, str]:
        """The engine type of each column of the relation, by lower-case name."""
        return {
            name.lower(): str(kind)
            for name, kind in zip(self.relation.columns, self.relation.types, strict=True)
        }

    def _operand(self, node: Column) -> _Val:
        """A column read as the operand of a call. A number that is not finite (it can only come
        from the data) is a failed operand, `overflow`, and is empty: no function of the engine
        is given infinity or NaN. A decimal is widened to 38 digits, keeping its scale, so that
        the arithmetic on it does not run out of room at the width of the column."""
        reference = named_column(node.name)
        kind = self._types.get(node.name.lower(), "")
        if kind in ("DOUBLE", "FLOAT"):
            finite = _isfinite(reference)
            return _Val(
                _case((finite, reference), otherwise=_NULL),
                {OVERFLOW: reference.isnotnull() & ~finite},
            )
        match = re.fullmatch(r"DECIMAL\((\d+),\s*(\d+)\)", kind)
        if match and int(match.group(1)) < 38:
            return _Val(reference.cast(f"DECIMAL(38,{int(match.group(2))})"))
        return _Val(reference)

    def _name(self, kind: str) -> str:
        self._counter += 1
        return f"{self._prefix}{kind}{self._counter}"

    def _height(self, node: PlanExpression, order: list[Call]) -> int:
        """One more than the highest of the arguments of a call; the calls in `order`, the
        arguments first."""
        if isinstance(node, Column | Literal):
            return 0
        if not isinstance(node, Call):
            # The first nodes of the plan vocabulary: no stage of their own.
            return max(self._height(child, order) for child in _legacy_children(node))
        found = self._heights.get(id(node))
        if found is not None:
            return found
        level = 1 + max((self._height(arg, order) for arg in node.args), default=0)
        self._heights[id(node)] = level
        order.append(node)
        return level

    def _read(self, node: PlanExpression) -> _Val:
        """What the stage above reads of a node: a constant, a column, or a staged column."""
        if isinstance(node, Literal):
            return _Val(_const(node.value))
        if isinstance(node, Column):
            return _Val(named_column(node.name))
        if isinstance(node, Call):
            return self._staged[id(node)]
        return _legacy(node, self._read)

    def _evaluate(self, node: Call) -> _Val:
        args = [self._operand(a) if isinstance(a, Column) else self._read(a) for a in node.args]
        if node.op in _CONTROL:
            result = _CONTROL[node.op](self._context, node, args)
        elif node.op in _PLAIN:
            result = _plain(self._context, node, args)
        else:  # pragma: no cover - the plan model lists the operations of the two tables
            raise ValidationFailedError(f"the operation {node.op} is not generated")
        return _sticky(args, result)

    def _stage(self, nodes: list[Call]) -> None:
        """The calls of one height, as columns of the relation."""
        columns: list[Expression] = []
        produced: dict[int, _Val] = {}
        for node in nodes:
            result = self._evaluate(node)
            value_name = self._name("v")
            columns.append(result.v.alias(value_name))
            flags: dict[str, Expression] = {}
            for kind, flag in result.failures.items():
                flag_name = self._name("f")
                columns.append(flag.alias(flag_name))
                flags[kind] = ColumnExpression(flag_name)
                self._flag_names[id(flags[kind])] = flag_name
            produced[id(node)] = _Val(ColumnExpression(value_name), flags)
        self.relation = self.relation.project(StarExpression(), *columns)
        self._types = self._column_types()
        self._staged.update(produced)

    def _record(self, expression: PlanExpression, extra: list[Expression]) -> Compiled:
        """The result of one expression, and its failures as the ones to count."""
        value = self._read(expression)
        for kind, flag in value.failures.items():
            name = self._flag_names.get(id(flag))
            if name is None:
                # A failure that is a combination (of a comparison of two calls): named here.
                name = self._name("f")
                extra.append(flag.alias(name))
            self.failure_columns.setdefault(kind, []).append(name)
        return Compiled(value.v, value.failures)

    def compile(self, expressions: list[PlanExpression]) -> list[Compiled]:
        """The values and failures of `expressions`, computed as columns of `self.relation`."""
        for expression in expressions:
            _check_size(expression)
        order: list[Call] = []
        for expression in expressions:
            self._height(expression, order)
        levels: dict[int, list[Call]] = {}
        for node in order:
            levels.setdefault(self._heights[id(node)], []).append(node)
        for level in sorted(levels):
            self._stage(levels[level])
        extra: list[Expression] = []
        results = [self._record(expression, extra) for expression in expressions]
        if extra:
            self.relation = self.relation.project(StarExpression(), *extra)
        return results

    def rule_predicate(self, compiled: Compiled) -> Expression:
        """A security rule: true only where the rule holds. A rule that failed, or that read an
        attribute the user lacks, grants nothing, whatever the comparison."""
        missing = compiled.failures.get(MISSING_ATTRIBUTE)
        granted = _yes(compiled.value)
        failed = _any(compiled.failures)
        if failed is not None:
            granted = granted & ~failed
        if missing is not None:
            granted = granted & ~missing
        return granted


def count_warnings(
    relation: duckdb.DuckDBPyRelation, failure_columns: Mapping[str, list[str]]
) -> list[QueryWarning]:
    """The number of rows of `relation` where each kind of failure happened, for the kinds that
    happened at least once. `relation` is a staged relation (`Stager.relation`)."""
    found = []
    for kind in KINDS:
        columns = failure_columns.get(kind)
        if not columns:
            continue
        rows = relation.filter(_or(*(ColumnExpression(name) for name in columns))).aggregate(
            "count(*)"
        )
        count = rows.fetchone()
        if count is not None and count[0]:
            found.append(QueryWarning(kind, int(count[0])))
    return found
