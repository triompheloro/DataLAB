# SPDX-License-Identifier: AGPL-3.0-or-later
"""SQL is never built from values (NFR-SEC-008; conventions.md, "Python", "SQL text").

Usage: sql_strings.py [ROOT]. Scans the Python files under ROOT/services, ROOT/packages and
ROOT/tests and prints one line per string that builds SQL by interpolation: an f-string, `+`,
`%` or `.format()` whose text starts like an SQL statement, or that is passed to `text()`,
`execute()` and the like. The one accepted interpolation is an identifier quoted by
`quote_identifier()` inside an f-string; values are bound parameters.
"""

import ast
import re
import sys
from collections.abc import Iterator
from pathlib import Path

FOLDERS = ("services", "packages", "tests")
EXECUTING = {"text", "execute", "exec_driver_sql", "executemany", "fetch", "fetchrow", "fetchval"}
STATEMENT = re.compile(
    r"^\s*(SELECT|INSERT|UPDATE|DELETE|CREATE|DROP|ALTER|WITH|GRANT|REVOKE|TRUNCATE|COPY|SET)\b",
    re.IGNORECASE,
)
QUOTING_HELPER = "quote_identifier"
MESSAGE = (
    "SQL built by interpolation: bind values as parameters, "
    "quote identifiers with quote_identifier()"
)


def _is_quoted_identifier(node: ast.expr) -> bool:
    if not isinstance(node, ast.Call):
        return False
    function = node.func
    name = function.attr if isinstance(function, ast.Attribute) else getattr(function, "id", "")
    return name == QUOTING_HELPER


def _constant(node: ast.expr) -> bool:
    """Literal strings joined together: nothing comes from a value."""
    if isinstance(node, ast.BinOp):
        return _constant(node.left) and _constant(node.right)
    return isinstance(node, ast.Constant)


def _leading_text(node: ast.expr) -> str | None:
    """The literal text a string expression starts with, when it is built dynamically."""
    if isinstance(node, ast.JoinedStr):
        if all(
            _is_quoted_identifier(part.value)
            for part in node.values
            if isinstance(part, ast.FormattedValue)
        ):
            return None
        first = node.values[0] if node.values else None
        return (
            first.value if isinstance(first, ast.Constant) and isinstance(first.value, str) else ""
        )
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add | ast.Mod):
        if _constant(node):
            return None
        left = node.left
        if isinstance(left, ast.Constant) and isinstance(left.value, str):
            return left.value
        inner = _leading_text(left)
        if inner is not None:
            return inner
        right = node.right
        if isinstance(right, ast.Constant) and isinstance(right.value, str):
            return ""
        return None
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "format"
        and isinstance(node.func.value, ast.Constant)
        and isinstance(node.func.value.value, str)
    ):
        return node.func.value.value
    return None


def problems(tree: ast.Module) -> Iterator[int]:
    reported: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            function = node.func
            name = (
                function.attr
                if isinstance(function, ast.Attribute)
                else getattr(function, "id", "")
            )
            if name in EXECUTING and node.args and _leading_text(node.args[0]) is not None:
                reported.add(node.args[0].lineno)
        if isinstance(node, ast.JoinedStr | ast.BinOp | ast.Call):
            start = _leading_text(node)
            if start is not None and STATEMENT.match(start):
                reported.add(node.lineno)
    yield from sorted(reported)


def main(argv: list[str]) -> int:
    root = Path(argv[1]) if len(argv) > 1 else Path()
    found = 0
    for folder in FOLDERS:
        for path in sorted((root / folder).rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for line in problems(tree):
                print(f"{path.relative_to(root)}:{line}: {MESSAGE}")
                found += 1
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
