# SPDX-License-Identifier: AGPL-3.0-or-later
"""SQL is never built from values (NFR-SEC-008; conventions.md, "Python", "SQL text").

Usage: sql_strings.py [ROOT]. Scans the Python files under ROOT/services, ROOT/packages and
ROOT/tests. The SQL argument of `text()`, `execute()`, `exec_driver_sql()`, `literal_column()`
and `DDL()` must be safe, which is an allow-list:

- a string literal, or literals joined with `+`;
- an f-string or a `+` whose only non-literal parts are `quote_identifier(...)`;
- a name assigned only from safe expressions in its function (or, at module level, in the
  module), or a parameter annotated with a type other than `str` (a statement object, whose own
  `text()` is checked where it is made);
- any other call except string building (`.format()`, `.join()`), such as `select(...)`.

Everything else is reported, and so is any string built by interpolation whose text starts like
an upper-case SQL statement, wherever it appears.
"""

import ast
import re
import sys
from collections.abc import Iterator
from pathlib import Path

FOLDERS = ("services", "packages", "tests")
SINKS = {"text", "execute", "exec_driver_sql", "literal_column", "DDL"}
STRING_BUILDERS = {"format", "join", "format_map"}
QUOTING_HELPER = "quote_identifier"
# Upper case only: conventions.md writes SQL keywords in upper case, and prose such as
# f"Update {name} failed" must not be mistaken for SQL.
STATEMENT = re.compile(
    r"^\s*(SELECT|INSERT|UPDATE|DELETE|CREATE|DROP|ALTER|WITH|GRANT|REVOKE|TRUNCATE|COPY|SET)\b"
)
MESSAGE = (
    "SQL built by interpolation: bind values as parameters, "
    "quote identifiers with quote_identifier()"
)


def _name(node: ast.expr) -> str:
    if isinstance(node, ast.Attribute):
        return node.attr
    return node.id if isinstance(node, ast.Name) else ""


Function = ast.FunctionDef | ast.AsyncFunctionDef


class Scope:
    """Assignments and annotated parameters visible to one function or to the module."""

    def __init__(self, node: ast.Module | Function, parent: Scope | None) -> None:
        self.parent = parent
        self.assigned: dict[str, list[ast.expr]] = {}
        self.parameters: dict[str, ast.expr | None] = {}
        if isinstance(node, Function):
            arguments = node.args
            for argument in [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs]:
                self.parameters[argument.arg] = argument.annotation
        for statement in node.body:
            for child in ast.walk(statement):
                self._record(child)

    def _record(self, child: ast.AST) -> None:
        if isinstance(child, ast.Assign):
            targets = [target.id for target in child.targets if isinstance(target, ast.Name)]
            value: ast.expr | None = child.value
        elif isinstance(child, ast.AnnAssign | ast.AugAssign) and isinstance(
            child.target, ast.Name
        ):
            targets = [child.target.id]
            # `sql += part` builds a string step by step: never accepted.
            value = ast.Constant(None) if isinstance(child, ast.AugAssign) else child.value
        elif isinstance(child, ast.For) and isinstance(child.target, ast.Name):
            # A loop over literal items takes each of them in turn; any other loop is unknown.
            items = child.iter.elts if isinstance(child.iter, ast.Tuple | ast.List) else []
            for item in items or [ast.Constant(None)]:
                self.assigned.setdefault(child.target.id, []).append(item)
            return
        else:
            return
        if value is not None:
            for target in targets:
                self.assigned.setdefault(target, []).append(value)


def _quoted(node: ast.expr) -> bool:
    return isinstance(node, ast.Call) and _name(node.func) == QUOTING_HELPER


def safe(node: ast.expr, scope: Scope | None, seen: frozenset[str] = frozenset()) -> bool:
    if isinstance(node, ast.Constant):
        return isinstance(node.value, str)
    if isinstance(node, ast.JoinedStr):
        return all(
            _quoted(part.value) for part in node.values if isinstance(part, ast.FormattedValue)
        )
    if isinstance(node, ast.BinOp):
        return isinstance(node.op, ast.Add) and all(
            _quoted(side) or safe(side, scope, seen) for side in (node.left, node.right)
        )
    if isinstance(node, ast.Call):
        return _quoted(node) or _name(node.func) not in STRING_BUILDERS
    if isinstance(node, ast.Name) and node.id not in seen:
        current = scope
        while current is not None:
            if node.id in current.assigned:
                values = current.assigned[node.id]
                return all(safe(value, current, seen | {node.id}) for value in values)
            if node.id in current.parameters:
                annotation = current.parameters[node.id]
                return annotation is not None and not (
                    isinstance(annotation, ast.Name) and annotation.id == "str"
                )
            current = current.parent
    return False


def _leading_text(node: ast.expr) -> str:
    if isinstance(node, ast.JoinedStr) and node.values:
        first = node.values[0]
        return (
            first.value if isinstance(first, ast.Constant) and isinstance(first.value, str) else ""
        )
    if isinstance(node, ast.BinOp):
        left = node.left
        if isinstance(left, ast.Constant) and isinstance(left.value, str):
            return left.value
        return _leading_text(left)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        target = node.func.value
        if isinstance(target, ast.Constant) and isinstance(target.value, str):
            return target.value
    return ""


def _builds_string(node: ast.AST) -> bool:
    if isinstance(node, ast.JoinedStr):
        return True
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add | ast.Mod):
        return True
    return isinstance(node, ast.Call) and _name(node.func) in STRING_BUILDERS


def _check(node: ast.AST, scope: Scope, reported: set[int]) -> None:
    for child in ast.iter_child_nodes(node):
        if isinstance(child, Function):
            _check(child, Scope(child, scope), reported)
            continue
        if isinstance(child, ast.Call) and _name(child.func) in SINKS and child.args:
            if not safe(child.args[0], scope):
                reported.add(child.args[0].lineno)
        if (
            isinstance(child, ast.expr)
            and _builds_string(child)
            and STATEMENT.match(_leading_text(child))
            and not safe(child, scope)
        ):
            reported.add(child.lineno)
        _check(child, scope, reported)


def problems(tree: ast.Module) -> Iterator[int]:
    reported: set[int] = set()
    _check(tree, Scope(tree, None), reported)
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
