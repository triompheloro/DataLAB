# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the generators of expressions share (WP-M2-06, WP-M2-07): the kinds of failure, the small
builders of engine expressions, the value of a staged node and the context of a query. The
operations are in `expressions.py` (logic, math, conversions) and `text_date.py` (text, dates and
times)."""

import datetime
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, Final

from datalab_common.errors import PermissionDeniedError, ValidationFailedError
from duckdb import (
    CaseExpression,
    CoalesceOperator,
    ConstantExpression,
    Expression,
    FunctionExpression,
)

from datalab_query.planner.plan import Call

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


@dataclass(frozen=True)
class UserFacts:
    """What USEREMAIL, USERGROUPS, USERATTRIBUTE and USERINGROUP read: values of the security
    context the API service passed with the query, never anything of the plan."""

    email: str | None = None
    groups: tuple[str, ...] = ()
    attributes: Mapping[str, str] = field(default_factory=dict)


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
    now: datetime.datetime | None = None
    # The one instant of the query, read by TODAY and NOW: never the clock of a row.


def _need_now(context: _Context) -> datetime.datetime:
    """The instant of the query, given by the caller as a time zone aware value."""
    if context.now is None:
        raise ValidationFailedError("TODAY and NOW need the instant of the query")
    return context.now.astimezone(datetime.UTC)


def _need_user(context: _Context) -> UserFacts:
    if context.user is None:
        # Deny by default: without a security context, a user function has nothing to read.
        raise PermissionDeniedError("a user function was used without a security context")
    return context.user


def _values(args: list[_Val]) -> list[Expression]:
    return [a.v for a in args]


def _isfinite(value: Expression) -> Expression:
    return _yes(_fn("isfinite", value))
