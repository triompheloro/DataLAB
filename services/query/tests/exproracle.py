# SPDX-License-Identifier: AGPL-3.0-or-later
"""The expected values of the expression tests, computed in plain Python from the rules of
expression-language.md and nothing else: no SQL, no DuckDB, no code of the generator. ROUND and
its family use the `decimal` module (decision 209), so that they do not share the engine's double
arithmetic.
"""

import decimal
import math
import re
from collections.abc import Callable
from typing import Any

INT_MIN, INT_MAX = -(2**63), 2**63 - 1
NUMBER = re.compile(r"^ *[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)? *$")


class FailError(Exception):
    """An operation that would be an error in a sheet: empty in a dataset, and counted."""

    def __init__(self, kind: str) -> None:
        super().__init__(kind)
        self.kind = kind


def n(value: Any) -> Any:
    """Empty is zero in arithmetic."""
    return 0 if value is None else value


def check_int(value: int) -> int:
    if not INT_MIN <= value <= INT_MAX:
        raise FailError("overflow")
    return value


def check_float(value: float) -> float:
    if not math.isfinite(value):
        raise FailError("overflow")
    return value


def parse_number(text: str | None) -> float | None:
    """Text to a number as arithmetic does it; empty stays empty, anything else that is not a
    number is a failed conversion."""
    if text is None:
        return None
    if not NUMBER.match(text):
        raise FailError("invalid_conversion")
    return check_float(float(text.strip()))


def digits15(value: float) -> decimal.Decimal:
    """The value limited to 15 significant digits, as a decimal."""
    return decimal.Decimal(format(value, ".14e"))


def round_decimal(value: float | int | decimal.Decimal, digits: int, mode: str) -> Any:
    """ROUND (`half`), ROUNDUP (`up`), ROUNDDOWN and TRUNC (`down`) on the decimal value."""
    rounding = {
        "half": decimal.ROUND_HALF_UP,
        "up": decimal.ROUND_UP,
        "down": decimal.ROUND_DOWN,
    }[mode]
    context = decimal.Context(prec=60, rounding=rounding)
    if isinstance(value, float):
        exact = digits15(value)
    else:
        exact = decimal.Decimal(value)
    quantum = decimal.Decimal(1).scaleb(-digits)
    return exact.quantize(quantum, rounding=rounding, context=context)


def round_float(value: float, digits: int, mode: str) -> float:
    return float(round_decimal(value, digits, mode))


def round_int(value: int, digits: int, mode: str) -> int:
    if digits >= 0:
        return value
    return check_int(int(round_decimal(value, digits, mode)))


def excel_mod(a: Any, d: Any) -> Any:
    """The result has the sign of the divisor, which is Python's own modulo."""
    if d == 0:
        raise FailError("division_by_zero")
    return check_int(a % d) if isinstance(a, int) and isinstance(d, int) else check_float(a % d)


def text_of_number(value: float) -> str:
    return "0" if value == 0 else (f"{value:.15g}").upper()


def lower(value: str | None) -> str:
    return (value or "").lower()


Rows = list[dict[str, Any]]


def expected(
    rows: Rows, function: Callable[[dict[str, Any]], Any]
) -> tuple[list[Any], dict[str, int]]:
    """The values of `function` over the rows, and how many rows failed, by kind."""
    values: list[Any] = []
    failures: dict[str, int] = {}
    for row in rows:
        try:
            values.append(function(row))
        except FailError as failure:
            values.append(None)
            failures[failure.kind] = failures.get(failure.kind, 0) + 1
    return values, failures
