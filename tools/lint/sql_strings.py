# SPDX-License-Identifier: AGPL-3.0-or-later
"""SQL is never built from values (NFR-SEC-008; conventions.md, "Python", "SQL text").

Usage: sql_strings.py [ROOT]. Scans the Python files under ROOT/services, ROOT/packages and
ROOT/tests. The SQL argument of `text()`, `execute()`, `exec_driver_sql()`, `literal_column()`
and `DDL()` must be safe, which is an allow-list:

- SQL text: a string literal, literals joined with `+`, or an f-string or `+` whose only
  non-literal parts are `quote_identifier(...)` (or names assigned only from it);
- a statement object: a call of an SQLAlchemy construct (`select(...)`, `text(...)`), anything
  reached from `sa`, `sqlalchemy`, `func` or `tables` (`tables.group.insert()`), a statement
  method on a statement (`select(t).where(...)`), or a function of the same module whose every
  `return` is safe;
- a name assigned only from safe expressions in its own function (or at module level), or a
  parameter annotated with a statement type such as `TextClause`, alone or with `None`.

Everything else is reported: `str(value)`, string methods, `str` or `Any` parameters, and names
bound in any other way (unpacking, `:=`, `with … as`, comprehensions). So is any string built by
interpolation whose text starts like an upper-case SQL statement, wherever it appears.
"""

import ast
import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

FOLDERS = ("services", "packages", "tests")
# Calls taking SQL text; `execute` takes statement objects too. The SQL is the first positional
# argument or one of the keyword arguments below.
TEXT_SINKS = {"text", "exec_driver_sql", "literal_column", "DDL", "TextClause"}
SQL_KEYWORDS = {"text", "statement", "sql"}
STRING_BUILDERS = {"format", "join", "format_map"}
QUOTING_HELPER = "quote_identifier"
# Calls that make statement objects.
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
# Imports whose names are statement builders, never strings: SQLAlchemy and the table
# definitions of datalab_api.db (`from datalab_api.db import tables`, or a table from it).
STATEMENT_MODULES = ("sqlalchemy", "datalab_api.db.tables")
# Methods of statement objects. Called on anything that is not a statement (a string, a
# parameter), they are not accepted.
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
    "execution_options",
    "from_select",
    "prefix_with",
    "suffix_with",
    "with_only_columns",
    "add_columns",
    "params",
    "alias",
    "union",
    "union_all",
}
# Parameter annotations naming statement objects: their `text()` is checked where it is made.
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
# Upper case only: conventions.md writes SQL keywords in upper case, and prose such as
# f"Update {name} failed" must not be mistaken for SQL.
STATEMENT = re.compile(
    r"^\s*(SELECT|INSERT|UPDATE|DELETE|CREATE|DROP|ALTER|WITH|GRANT|REVOKE|TRUNCATE|COPY|SET)\b"
)
MESSAGE = (
    "SQL built by interpolation: bind values as parameters, "
    "quote identifiers with quote_identifier()"
)
# What a name bound in a way the lint does not follow resolves to: never safe.
UNKNOWN = ast.Constant(None)

Function = ast.FunctionDef | ast.AsyncFunctionDef
NESTED = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)


def _statement_import(module: str, name: str) -> bool:
    return (
        module == "sqlalchemy"
        or module.startswith("sqlalchemy.")
        or module == "datalab_api.db.tables"
        or (module == "datalab_api.db" and name == "tables")
    )


def _name(node: ast.expr) -> str:
    if isinstance(node, ast.Attribute):
        return node.attr
    return node.id if isinstance(node, ast.Name) else ""


def _root(node: ast.expr) -> str:
    while isinstance(node, ast.Attribute | ast.Call | ast.Subscript):
        node = node.func if isinstance(node, ast.Call) else node.value
    return node.id if isinstance(node, ast.Name) else ""


def _is_none(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and node.value is None


def _own_nodes(body: list[ast.stmt]) -> Iterator[ast.AST]:
    """Nodes of a body, without descending into nested functions, classes or lambdas."""
    pending: list[ast.AST] = list(body)
    while pending:
        node = pending.pop()
        yield node
        pending.extend(
            child for child in ast.iter_child_nodes(node) if not isinstance(child, NESTED)
        )


def _target_names(target: ast.expr | None) -> list[str]:
    if target is None:
        return []
    return [node.id for node in ast.walk(target) if isinstance(node, ast.Name)]


def _bindings(child: ast.AST) -> list[tuple[str, ast.expr]]:
    """The names a statement binds, each with the value it takes or UNKNOWN."""
    if isinstance(child, ast.Assign):
        return [
            (name, child.value if isinstance(target, ast.Name) else UNKNOWN)
            for target in child.targets
            for name in _target_names(target)
        ]
    if isinstance(child, ast.AnnAssign) and isinstance(child.target, ast.Name):
        return [(child.target.id, child.value if child.value is not None else UNKNOWN)]
    if isinstance(child, ast.For | ast.AsyncFor):
        items = child.iter.elts if isinstance(child.iter, ast.Tuple | ast.List) else []
        if isinstance(child.target, ast.Name) and items:
            # A loop over literal items takes each of them in turn.
            return [(child.target.id, item) for item in items]
        return [(name, UNKNOWN) for name in _target_names(child.target)]
    if isinstance(child, ast.AugAssign | ast.NamedExpr | ast.comprehension):
        # `sql += part`, `(sql := …)` and comprehension variables are not followed.
        return [(name, UNKNOWN) for name in _target_names(child.target)]
    if isinstance(child, ast.withitem):
        return [(name, UNKNOWN) for name in _target_names(child.optional_vars)]
    if isinstance(child, ast.ExceptHandler | ast.MatchAs | ast.MatchStar) and child.name:
        return [(child.name, UNKNOWN)]
    if isinstance(child, ast.Global | ast.Nonlocal):
        return [(name, UNKNOWN) for name in child.names]
    return []


@dataclass(frozen=True)
class Binding:
    scope: Scope
    values: list[ast.expr]
    parameter: bool
    annotation: ast.expr | None


def _imports(body: list[ast.stmt]) -> tuple[dict[str, bool], dict[str, str]]:
    """Imported names, each with whether it comes from a statement module, and the original
    name of each one imported from SQLAlchemy (so `text as sql_text` is still `text`)."""
    found: dict[str, bool] = {}
    originals: dict[str, str] = {}
    for child in _own_nodes(body):
        if isinstance(child, ast.Import):
            for alias in child.names:
                name = alias.asname or alias.name.split(".")[0]
                found[name] = _statement_import(alias.name, "")
        elif isinstance(child, ast.ImportFrom):
            module = child.module or ""
            for alias in child.names:
                name = alias.asname or alias.name
                found[name] = _statement_import(module, alias.name)
                if module == "sqlalchemy" or module.startswith("sqlalchemy."):
                    originals[name] = alias.name
    return found, originals


class Scope:
    """What each name of one function, lambda or module may hold."""

    def __init__(self, node: ast.Module | Function | ast.Lambda, parent: Scope | None) -> None:
        self.parent = parent
        self.assigned: dict[str, list[ast.expr]] = {}
        self.parameters: dict[str, ast.expr | None] = {}
        body = [] if isinstance(node, ast.Lambda) else node.body
        # Imported names, each with whether it comes from a statement module.
        self.imported, self.originals = _imports(body)
        self.functions: dict[str, Function] = {
            statement.name: statement for statement in body if isinstance(statement, Function)
        }
        if isinstance(node, Function | ast.Lambda):
            arguments = node.args
            for argument in [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs]:
                self.parameters[argument.arg] = argument.annotation
            for extra in (arguments.vararg, arguments.kwarg):
                if extra is not None:
                    self.parameters[extra.arg] = None
        for child in _own_nodes(body):
            for name, value in _bindings(child):
                self.assigned.setdefault(name, []).append(value)

    def lookup(self, name: str) -> Binding | None:
        """Where a name is bound, with its assigned values and, for a parameter, its annotation."""
        current: Scope | None = self
        while current is not None:
            if name in current.assigned or name in current.parameters:
                return Binding(
                    current,
                    current.assigned.get(name, []),
                    name in current.parameters,
                    current.parameters.get(name),
                )
            if name in current.imported:
                return None
            current = current.parent
        return None

    def original(self, name: str) -> str:
        """The SQLAlchemy name an imported alias stands for, or the name itself."""
        current: Scope | None = self
        while current is not None:
            if name in current.assigned or name in current.parameters:
                return name
            if name in current.imported:
                return current.originals.get(name, name)
            current = current.parent
        return name

    def statement_import(self, name: str) -> bool:
        """`name` is imported from a statement module and not rebound on the way."""
        current: Scope | None = self
        while current is not None:
            if name in current.assigned or name in current.parameters:
                return False
            if name in current.imported:
                return current.imported[name]
            current = current.parent
        return False

    def returns(self, name: str) -> tuple[Scope, list[ast.expr]] | None:
        """The scope and `return` values of a function of this module, if it is one."""
        current: Scope | None = self
        while current is not None:
            if name in current.functions:
                defined = current.functions[name]
                values = [
                    child.value
                    for child in _own_nodes(defined.body)
                    if isinstance(child, ast.Return) and child.value is not None
                ]
                return Scope(defined, current), values
            current = current.parent
        return None


def _quoted(node: ast.expr, scope: Scope | None) -> bool:
    """`quote_identifier(...)`, or a name assigned only from it."""
    if isinstance(node, ast.Call):
        return _name(node.func) == QUOTING_HELPER
    if isinstance(node, ast.Name) and scope is not None:
        found = scope.lookup(node.id)
        if found is not None and found.values and not found.parameter:
            return all(_quoted(value, None) for value in found.values)
    return False


def _statement_type(annotation: ast.expr | None) -> bool:
    """A parameter annotation naming only statement objects, possibly with `None`."""
    if isinstance(annotation, ast.Name | ast.Attribute):
        return _name(annotation) in STATEMENT_TYPES
    if isinstance(annotation, ast.BinOp) and isinstance(annotation.op, ast.BitOr):
        named = [side for side in (annotation.left, annotation.right) if not _is_none(side)]
        return bool(named) and all(_statement_type(side) for side in named)
    if isinstance(annotation, ast.Subscript):
        if _name(annotation.value) == "Optional":
            return _statement_type(annotation.slice)
        # A generic statement type, as strict typing requires: `Select[tuple[int]]`.
        return _name(annotation.value) in STATEMENT_TYPES
    return False


def _from_function(node: ast.expr, scope: Scope | None, check: str, seen: frozenset[str]) -> bool:
    """A call of a function of this module whose every `return` passes `check`."""
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)) or scope is None:
        return False
    name = node.func.id
    key = f"{name}()"
    found = scope.returns(name)
    if found is None or key in seen:
        return False
    inner, values = found
    test = _sql_text if check == "text" else _statement
    return bool(values) and all(test(value, inner, seen | {key}) for value in values)


def _from_name(node: ast.expr, scope: Scope | None, check: str, seen: frozenset[str]) -> bool:
    """A name whose every binding passes `check`; a parameter needs a statement annotation.

    A binding that refers to the name itself (`stmt = stmt.limit(1)`) is checked assuming the
    name is safe, which holds when every other binding is: so a query built step by step is
    accepted, as long as it starts from a safe value."""
    if not isinstance(node, ast.Name) or scope is None:
        return False
    key = f"{check}:{node.id}"
    if key in seen:
        return True
    found = scope.lookup(node.id)
    if found is None:
        return False
    if found.parameter and not (check == "statement" and _statement_type(found.annotation)):
        return False
    starts = found.parameter or any(_root(value) != node.id for value in found.values)
    test = _sql_text if check == "text" else _statement
    return starts and all(test(value, found.scope, seen | {key}) for value in found.values)


def _sql_text(node: ast.expr, scope: Scope | None, seen: frozenset[str] = frozenset()) -> bool:
    """Literal SQL text, with quoted identifiers at most."""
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
            _quoted(side, scope) or _sql_text(side, scope, seen) for side in (node.left, node.right)
        )
    if isinstance(node, ast.IfExp):
        return _sql_text(node.body, scope, seen) and _sql_text(node.orelse, scope, seen)
    return _from_name(node, scope, "text", seen) or _from_function(node, scope, "text", seen)


def _statement(node: ast.expr, scope: Scope | None, seen: frozenset[str] = frozenset()) -> bool:
    """A statement object, never a string."""
    if isinstance(node, ast.IfExp):
        return _statement(node.body, scope, seen) and _statement(node.orelse, scope, seen)
    if isinstance(node, ast.Call):
        function = node.func
        if isinstance(function, ast.Name):
            return function.id in SQL_CONSTRUCTS or _from_function(node, scope, "statement", seen)
        if isinstance(function, ast.Attribute):
            if _from_statement_module(function, scope):
                return True
            return function.attr in SQL_METHODS and _statement(function.value, scope, seen)
        return False
    if isinstance(node, ast.Attribute):
        return _from_statement_module(node, scope)
    return _from_name(node, scope, "statement", seen)


def _from_statement_module(node: ast.expr, scope: Scope | None) -> bool:
    """An attribute chain rooted at a name imported from SQLAlchemy or the table definitions."""
    root = _root(node)
    return bool(root) and scope is not None and scope.statement_import(root)


def _sql_argument(call: ast.Call) -> ast.expr | None:
    if call.args:
        return call.args[0]
    for keyword in call.keywords:
        if keyword.arg in SQL_KEYWORDS:
            return keyword.value
    return None


def _called(call: ast.Call, scope: Scope) -> str:
    """The called name, through import aliases of SQLAlchemy names."""
    name = _name(call.func)
    return scope.original(name) if isinstance(call.func, ast.Name) else name


def _literal_column(call: ast.Call, scope: Scope) -> bool:
    """`column(..., is_literal=True)` takes SQL text, like `literal_column`."""
    return _called(call, scope) == "column" and any(
        keyword.arg == "is_literal"
        and not (isinstance(keyword.value, ast.Constant) and keyword.value.value is False)
        for keyword in call.keywords
    )


def _unsafe_sink(call: ast.Call, scope: Scope) -> ast.expr | None:
    """The SQL argument of a call that takes SQL, when it is not safe."""
    name = _called(call, scope)
    takes_text = name in TEXT_SINKS or _literal_column(call, scope)
    if not takes_text and name != "execute":
        return None
    argument = _sql_argument(call)
    if argument is None:
        return None
    if _sql_text(argument, scope) or (not takes_text and _statement(argument, scope)):
        return None
    return argument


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
        if isinstance(child, Function | ast.Lambda):
            _check(child, Scope(child, scope), reported)
            continue
        if isinstance(child, ast.Call) and (argument := _unsafe_sink(child, scope)) is not None:
            reported.add(argument.lineno)
        if (
            isinstance(child, ast.expr)
            and _builds_string(child)
            and STATEMENT.match(_leading_text(child))
            and not _sql_text(child, scope)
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
