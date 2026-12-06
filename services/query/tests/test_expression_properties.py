# SPDX-License-Identifier: AGPL-3.0-or-later
"""Seeded random values against the oracle: the numbers that are most likely to be wrong are the
ones near a tie or a limit (WP-M2-06, "wrong numbers are the worst defect")."""

import math
import random
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from . import exproracle as o
from .exprkit import Columns, evaluate

ROWS = 3000
Operation = Callable[[Any, Any], Any]
Cases = list[tuple[str, Operation]]


def doubles(seed: int) -> list[float]:
    rng = random.Random(seed)  # noqa: S311 - a fixed seed, not a secret
    values: list[float] = []
    for _ in range(ROWS):
        kind = rng.randrange(5)
        if kind == 0:
            values.append(round(rng.uniform(-1000, 1000), rng.randrange(0, 6)))
        elif kind == 1:
            # A tie: a number of digits and a final 5 that a double cannot hold exactly.
            digits = rng.randrange(0, 5)
            values.append(
                float(f"{rng.randrange(-999, 999)}.{rng.randrange(10**digits):0{digits}d}5")
            )
        elif kind == 2:
            values.append(rng.uniform(-1, 1) * 10 ** rng.randrange(-30, 30))
        elif kind == 3:
            values.append(float(rng.randrange(-(10**6), 10**6)) / 10 ** rng.randrange(0, 4))
        else:
            values.append(rng.choice([0.1 + 0.2, 1.005, 2.675, 1.15, 0.285, -1.005, 8.345, 5e-324]))
    return values


@pytest.mark.req("FR-EXPR-004")
@pytest.mark.parametrize(
    ("function", "mode"),
    [("ROUND", "half"), ("ROUNDUP", "up"), ("ROUNDDOWN", "down"), ("TRUNC", "down")],
)
def test_rounding_of_random_doubles_matches_the_decimal_oracle(
    tmp_path: Path, function: str, mode: str
) -> None:
    values = doubles(20260101)
    rng = random.Random(8)  # noqa: S311
    digits = [rng.randrange(-4, 9) for _ in values]
    columns: Columns = {"x": ("number", values), "d": ("integer", digits)}
    got = evaluate(tmp_path, f"{function}([x], [d])", columns)
    assert got.warnings == {}
    for value, digit, result in zip(values, digits, got.values, strict=True):
        assert result == o.round_float(value, digit, mode), (function, value, digit)


@pytest.mark.req("FR-EXPR-004")
def test_integer_arithmetic_of_random_integers_is_exact_or_a_counted_failure(
    tmp_path: Path,
) -> None:
    rng = random.Random(11)  # noqa: S311
    edge = [0, 1, -1, 2**31, -(2**31), 2**62, -(2**62), 2**63 - 1, -(2**63), 2**53 + 1]
    a = [
        rng.choice(edge) if rng.random() < 0.3 else rng.randrange(-(2**63), 2**63)
        for _ in range(ROWS)
    ]
    b = [
        rng.choice(edge) if rng.random() < 0.3 else rng.randrange(-(2**40), 2**40)
        for _ in range(ROWS)
    ]
    columns: Columns = {"a": ("integer", a), "b": ("integer", b)}
    exact_cases: Cases = [
        ("[a] + [b]", lambda x, y: x + y),
        ("[a] - [b]", lambda x, y: x - y),
        ("[a] * [b]", lambda x, y: x * y),
    ]
    for text, op in exact_cases:
        got = evaluate(tmp_path, text, columns)
        failures = 0
        for x, y, result in zip(a, b, got.values, strict=True):
            exact = op(x, y)
            if o.INT_MIN <= exact <= o.INT_MAX:
                assert result == exact, (text, x, y)
            else:
                assert result is None, (text, x, y)
                failures += 1
        assert got.warnings == ({"overflow": failures} if failures else {}), text
    division_cases: Cases = [
        ("MOD([a], [b])", lambda x, y: x % y),
        ("QUOTIENT([a], [b])", lambda x, y: abs(x) // abs(y) * (1 if (x < 0) == (y < 0) else -1)),
    ]
    for text, op in division_cases:
        got = evaluate(tmp_path, text, columns)
        zeros = 0
        for x, y, result in zip(a, b, got.values, strict=True):
            if y == 0:
                assert result is None
                zeros += 1
                continue
            exact = op(x, y)
            if o.INT_MIN <= exact <= o.INT_MAX:
                assert result == exact, (text, x, y)
        assert got.warnings.get("division_by_zero", 0) == zeros, text


@pytest.mark.req("FR-EXPR-004")
def test_the_float_operations_of_random_doubles_match_the_oracle(tmp_path: Path) -> None:
    rng = random.Random(13)  # noqa: S311
    x = [rng.uniform(-1e6, 1e6) * 10 ** rng.randrange(-8, 8) for _ in range(ROWS)]
    y = [rng.uniform(-1e3, 1e3) for _ in range(ROWS)]
    columns: Columns = {"x": ("number", x), "y": ("number", y)}
    float_cases: Cases = [
        ("[x] + [y]", lambda p, q: p + q),
        ("[x] * [y]", lambda p, q: p * q),
        ("[x] / [y]", lambda p, q: p / q),
        ("MOD([x], [y])", lambda p, q: p % q),
        ("ABS([x]) + SIGN([y])", lambda p, q: abs(p) + (1 if q > 0 else -1)),
        ("INT([x])", lambda p, q: float(math.floor(p))),
        ("ATAN2([x], [y])", lambda p, q: math.atan2(q, p)),
    ]
    for text, op in float_cases:
        got = evaluate(tmp_path, text, columns)
        assert got.warnings == {}, text
        for p, q, result in zip(x, y, got.values, strict=True):
            want: Any = op(p, q)
            assert math.isclose(result, want, rel_tol=1e-12, abs_tol=1e-300), (
                text,
                p,
                q,
                result,
                want,
            )
