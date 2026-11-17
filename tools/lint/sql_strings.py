# SPDX-License-Identifier: AGPL-3.0-or-later
"""SQL is never built from values (NFR-SEC-008; conventions.md, "Python", "SQL text").

Usage: sql_strings.py [ROOT]. Scans the Python files under ROOT/services, ROOT/packages and
ROOT/tests. The SQL argument of `text()`, `execute()`, `exec_driver_sql()`, `literal_column()`
and `DDL()` must be safe, which is an allow-list:

- a string literal, or literals joined with `+`;
- an f-string or a `+` whose only non-literal parts are `quote_identifier(...)`;
- a name assigned only from safe expressions in its function (or, at module level, in the
  module), or a parameter annotated with a statement type such as `TextClause` (whose own
  `text()` is checked where it is made); `str`, `str | None`, `Any` and the like are not;
- a call making a statement (`select(...)`, `text(...)`, `insert(t).values(...)`), or a function
  of the same module whose every `return` is safe. `str(value)` and string methods are not.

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
# Calls that make statement objects, not strings. Any other call, `str()` included, is unsafe
# unless it is a function of the same module whose every `return` is safe.
SQL_CONSTRUCTS = {
    "text",
    "select",
    "insert",
    "update",
    "delete",
    "table",
    "column",
    "literal",
    "bindparam",
    "and_",
    "or_",
    "not_",
    "exists",
    "union",
    "union_all",
    "case",
    "cast",
    "null",
    "true",
    "false",
    "tuple_",
    "values",
    "DDL",
}
SQL_METHODS = {
    "where",
    "values",
    "returning",
    "order_by",
    "group_by",
    "having",
    "limit",
    "offset",
    "join",
    "outerjoin",
    "select_from",
    "filter",
    "filter_by",
    "bindparams",
    "columns",
    "scalar_subquery",
    "subquery",
    "cte",
    "insert",
    "update",
    "delete",
    "select",
    "on_conflict_do_nothing",
    "on_conflict_do_update",
    "with_for_update",
    "distinct",
    "label",
    "in_",
    "is_",
    "lower",
    "upper",
    "count",
    "now",
    "coalesce",
    "max",
    "min",
    "sum",
    "where_clause",
}
# Parameter annotations that name statement objects: their `text()` is checked where it is made.
STATEMENT_TYPES = {
    "Executable",
    "ClauseElement",
    "TextClause",
    "Select",
    "Insert",
    "Update",
    "Delete",
    "TableClause",
    "ColumnElement",
    "DDL",
    "DDLElement",
}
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
        self.functions: dict[str, Function] = {
            statement.name: statement for statement in node.body if isinstance(statement, Function)
        }
        if isinstance(node, Function):
            arguments = node.args
            for argument in [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs]:
                self.parameters[argument.arg] = argument.annotation
        for statement in node.body:
            for child in ast.walk(statement):
                self._record(child)

    def function(self, name: str) -> Function | None:
        current: Scope | None = self
        while current is not None:
            if name in current.functions:
                return current.functions[name]
            current = current.parent
        return None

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


def _quoted(node: ast.expr, scope: Scope | None = None) -> bool:
    """`quote_identifier(...)`, or a name assigned only from it."""
    if isinstance(node, ast.Call):
        return _name(node.func) == QUOTING_HELPER
    current = scope
    while isinstance(node, ast.Name) and current is not None:
        if node.id in current.assigned:
            return all(_quoted(value) for value in current.assigned[node.id])
        current = current.parent
    return False


def _statement_type(annotation: ast.expr | None) -> bool:
    """A parameter annotation naming only statement objects, possibly with `None`."""
    if isinstance(annotation, ast.Name | ast.Attribute):
        return _name(annotation) in STATEMENT_TYPES
    if isinstance(annotation, ast.BinOp) and isinstance(annotation.op, ast.BitOr):
        sides = [annotation.left, annotation.right]
        named = [side for side in sides if not _is_none(side)]
        return bool(named) and all(_statement_type(side) for side in named)
    if isinstance(annotation, ast.Subscript) and _name(annotation.value) == "Optional":
        return _statement_type(annotation.slice)
    return False


def _is_none(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and node.value is None


def _safe_call(node: ast.Call, scope: Scope | None, seen: frozenset[str]) -> bool:
    function = node.func
    if _quoted(node):
        return True
    if isinstance(function, ast.Name):
        if function.id in SQL_CONSTRUCTS:
            return True
        defined = scope.function(function.id) if scope is not None else None
        if defined is None or function.id in seen:
            return False
        inner = Scope(defined, scope)
        returns = [
            child.value
            for child in ast.walk(defined)
            if isinstance(child, ast.Return) and child.value is not None
        ]
        return bool(returns) and all(safe(value, inner, seen | {function.id}) for value in returns)
    if isinstance(function, ast.Attribute):
        # A statement's own methods (`select(t).where(...)`, `func.lower(...)`), never a
        # string's (`"...".replace(...)`, `str(value).strip()`).
        receiver = function.value
        if isinstance(receiver, ast.Constant) or function.attr not in SQL_METHODS:
            return False
        if isinstance(receiver, ast.Call):
            return _safe_call(receiver, scope, seen)
        return isinstance(receiver, ast.Name | ast.Attribute)
    return False


def safe(node: ast.expr, scope: Scope | None, seen: frozenset[str] = frozenset()) -> bool:
    if isinstance(node, ast.Constant):
        return isinstance(node.value, str)
    if isinstance(node, ast.JoinedStr):
        return all(
            _quoted(part.value, scope)
            for part in node.values
            if isinstance(part, ast.FormattedValue)
        )
    if isinstance(node, ast.BinOp):
        return isinstance(node.op, ast.Add) and all(
            _quoted(side, scope) or safe(side, scope, seen) for side in (node.left, node.right)
        )
    if isinstance(node, ast.Call):
        return _safe_call(node, scope, seen)
    if isinstance(node, ast.Name) and node.id not in seen:
        current = scope
        while current is not None:
            if node.id in current.assigned:
                values = current.assigned[node.id]
                return all(safe(value, current, seen | {node.id}) for value in values)
            if node.id in current.parameters:
                return _statement_type(current.parameters[node.id])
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
