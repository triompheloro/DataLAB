# SPDX-License-Identifier: AGPL-3.0-or-later
"""The user SQL guard: a user's SELECT parsed (SQLGlot, DuckDB dialect) and converted into the
plan vocabulary, so that the security rewriter treats it like every other request
(query-engine.md, "User SQL guard"; WP-M2-09; NFR-SEC-007).

Nothing here executes SQL, and no text of the user is ever given to an engine: the tree is read,
and what has a node in the plan becomes that node; a construct with no plan node is refused, so
the guard is an allow-list by construction (an unknown clause, node or function is refused, not
passed). A table name is resolved to a dataset by the caller's resolver, which refuses what the
user may not read; a name of the system catalogues or a table function is refused before it is
asked. Where the plan's meaning is not SQL's (arithmetic, `UPPER` and the like read an empty value
as 0 or as empty text in the expression language, a NULL in SQL), the construct is refused rather
than given another meaning (query-engine.md, "Wrong numbers are the worst defect").
"""

import math
import secrets
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Final

import sqlglot
from datalab_common.errors import FieldProblem, ValidationFailedError
from sqlglot import TokenType, exp
from sqlglot.errors import SqlglotError

from datalab_query.guard.text import MAX_CHARS, TextRefusedError, UnknownInputError, scan
from datalab_query.planner.plan import (
    Aggregate,
    And,
    Column,
    Compare,
    Distinct,
    Filter,
    IsNull,
    Limit,
    Literal,
    Measure,
    Not,
    Or,
    PlanNode,
    Project,
    ProjectItem,
    Sort,
    SortKey,
    Union,
)
from datalab_query.planner.plan import Expression as PlanExpression
from datalab_query.planner.size import plan_size

REASONS: Final = (
    "sql_syntax",
    "sql_multiple_statements",
    "sql_not_a_select",
    "sql_unsupported",
    "sql_function_not_allowed",
    "sql_file_or_network",
    "sql_system_catalog",
    "sql_table_function",
    "sql_unknown_dataset",
    "sql_unknown_column",
    "sql_alias_required",
    "sql_recursive",
    "sql_too_large",
    "sql_forbidden_characters",
)
MAX_AST_NODES: Final = 5_000
MAX_CTES: Final = 32
MAX_DEPTH: Final = 16
MAX_PLAN_NODES: Final = 5_000
MAX_INT: Final = 2**63 - 1
SYSTEM_SCHEMAS: Final = frozenset(
    {"information_schema", "pg_catalog", "main", "temp", "system", "memory"}
)
SYSTEM_PREFIXES: Final = ("pg_", "duckdb_", "sqlite_", "pragma_", "information_schema")
FILE_FUNCTIONS: Final = frozenset(
    {"glob", "sniff_csv", "parquet_metadata", "parquet_schema", "parquet_file_metadata"}
)
FILE_PREFIXES: Final = ("read_", "http", "s3", "gcs", "azure", "hf", "json_scan", "csv_scan")
SELECT_ARGS: Final = frozenset(
    {"expressions", "from_", "where", "group", "order", "limit", "offset", "distinct", "with_"}
)
MEASURES: Final[dict[type[Any], str]] = {
    exp.Count: "count",
    exp.Sum: "sum",
    exp.Min: "min",
    exp.Max: "max",
    exp.Avg: "avg",
}
# Expressions that are not calls of a function by name, though the parser makes them functions.
_CONSTRUCTS: Final = (
    exp.Cast, exp.TryCast, exp.Case, exp.If, exp.Exists, exp.Struct, exp.Array, exp.Map,
    exp.Subquery, exp.Select, exp.Window, exp.Interval,
)  # fmt: skip
COMPARES: Final[dict[type[Any], str]] = {
    exp.EQ: "eq", exp.NEQ: "ne", exp.LT: "lt", exp.LTE: "le", exp.GT: "gt", exp.GTE: "ge",
}  # fmt: skip


@dataclass(frozen=True)
class Relation:
    """A dataset or an input, as the caller resolves it: its plan, and its columns in order
    (None when they are not known, after a Python step)."""

    plan: PlanNode
    columns: tuple[str, ...] | None


@dataclass(frozen=True)
class Converted:
    plan: PlanNode
    columns: tuple[str, ...]


Resolver = Callable[[str], "Relation | None"]


class SqlRefusedError(ValidationFailedError):
    """The statement is refused: `reason` is one of `REASONS`, at the field `/code`."""

    def __init__(self, reason: str) -> None:
        super().__init__(
            f"the SQL is refused: {reason}",
            problems=(FieldProblem("/code", reason, reason),),
        )
        self.reason = reason


def convert(sql: str, resolver: Resolver) -> Converted:
    """The plan of a user's SELECT. A table name reaches the resolver as written, lower-cased
    when it is not quoted, so the resolver matches dataset names ignoring case. Raises
    SqlRefusedError, and whatever the resolver raises for a dataset the user may not read
    (PermissionDeniedError)."""
    return convert_step(sql, {}, resolver)


def convert_step(sql: str, inputs: Mapping[str, Relation], resolver: Resolver) -> Converted:
    """The plan of a code step's SELECT: `{name}` is the input of that name."""
    if len(sql) > MAX_CHARS:
        raise SqlRefusedError("sql_too_large")
    nonce = secrets.token_hex(8)
    names = {name: f"__dl_{nonce}_{index}" for index, name in enumerate(sorted(inputs))}
    try:
        text = scan(sql, names)
    except TextRefusedError as refused:
        raise SqlRefusedError(refused.reason) from None
    except UnknownInputError:
        raise SqlRefusedError("sql_unknown_dataset") from None
    placeholders = {names[name].lower(): relation for name, relation in inputs.items()}
    _refuse_comma_limit(text)
    tree = _parse(text)
    return _Converter(resolver, placeholders).root(tree)


def _refuse_comma_limit(text: str) -> None:
    """`LIMIT m, n`: the parser reads it as an offset and a limit, DuckDB does not accept it. It
    is found in the parser's tokens, so a comment cannot hide it and a string that holds the
    words is not refused."""
    try:
        tokens = sqlglot.tokenize(text, read="duckdb")
    except SqlglotError:
        raise SqlRefusedError("sql_syntax") from None
    kinds = [token.token_type for token in tokens]
    for index, kind in enumerate(kinds):
        if kind != TokenType.LIMIT:
            continue
        following = kinds[index + 1 : index + 4]
        # LIMIT [-] value , …
        if TokenType.COMMA in following[: 3 if following[:1] == [TokenType.DASH] else 2]:
            raise SqlRefusedError("sql_unsupported")


def _parse(text: str) -> Any:
    try:
        parsed = [item for item in sqlglot.parse(text, read="duckdb") if item is not None]
    except RecursionError:
        raise SqlRefusedError("sql_too_large") from None
    except SqlglotError:
        raise SqlRefusedError("sql_syntax") from None
    if not parsed:
        raise SqlRefusedError("sql_syntax")
    if len(parsed) > 1:
        raise SqlRefusedError("sql_multiple_statements")
    tree = parsed[0]
    count = 0
    for _ in tree.walk():
        count += 1
        if count > MAX_AST_NODES:
            raise SqlRefusedError("sql_too_large")
    return tree


def _name(identifier: Any) -> str:
    """The name an identifier has: unquoted names do not distinguish case."""
    text = str(identifier.name)
    return text if identifier.args.get("quoted") else text.lower()


def _function_name(node: Any) -> str:
    return (node.name if isinstance(node, exp.Anonymous) else node.sql_name()).lower()


def _function_refusal(name: str, *, table: bool = False) -> SqlRefusedError:
    """Why a function is refused: what it reads, or only that it is not on the list."""
    if name in FILE_FUNCTIONS or name.startswith(FILE_PREFIXES) or name.endswith("_scan"):
        return SqlRefusedError("sql_file_or_network")
    if name.startswith(SYSTEM_PREFIXES):
        return SqlRefusedError("sql_system_catalog")
    return SqlRefusedError("sql_table_function" if table else "sql_function_not_allowed")


@dataclass
class _Built:
    plan: PlanNode
    columns: tuple[str, ...] | None


class _Converter:
    def __init__(self, resolver: Resolver, placeholders: Mapping[str, Relation]) -> None:
        self.resolver = resolver
        self.placeholders = placeholders
        self.memo: dict[int, int] = {}

    # --- statements -----------------------------------------------------------------------

    def root(self, tree: Any) -> Converted:
        while isinstance(tree, exp.Subquery) and not tree.args.get("alias"):
            tree = tree.this
        if isinstance(tree, exp.Except | exp.Intersect):
            raise SqlRefusedError("sql_unsupported")
        if not isinstance(tree, exp.Select | exp.Union):
            raise SqlRefusedError("sql_not_a_select")
        built = self.query(tree, {}, 0)
        if plan_size(built.plan, self.memo) > MAX_PLAN_NODES:
            raise SqlRefusedError("sql_too_large")
        assert built.columns is not None  # noqa: S101 - a SELECT always names its columns
        return Converted(built.plan, built.columns)

    def query(self, node: Any, scope: dict[str, _Built], depth: int) -> _Built:
        if depth > MAX_DEPTH:
            raise SqlRefusedError("sql_too_large")
        scope = self.with_(node.args.get("with_"), scope, depth)
        if isinstance(node, exp.Union):
            return self.union(node, scope, depth)
        if isinstance(node, exp.Select):
            return self.select(node, scope, depth)
        raise SqlRefusedError("sql_unsupported")

    def with_(self, clause: Any | None, scope: dict[str, _Built], depth: int) -> dict[str, _Built]:
        if clause is None:
            return scope
        if clause.args.get("recursive"):
            raise SqlRefusedError("sql_recursive")
        ctes = clause.expressions
        if len(ctes) > MAX_CTES:
            raise SqlRefusedError("sql_too_large")
        scope = dict(scope)
        for cte in ctes:
            alias = cte.args.get("alias")
            if not isinstance(cte, exp.CTE) or alias is None or alias.args.get("columns"):
                raise SqlRefusedError("sql_unsupported")
            scope[_name(alias.this)] = self.query(cte.this, scope, depth + 1)
        return scope

    def union(self, node: exp.Union, scope: dict[str, _Built], depth: int) -> _Built:
        extra = {
            key
            for key, value in node.args.items()
            if value and key not in {"this", "expression", "distinct", "with_"}
        }
        if extra:
            raise SqlRefusedError("sql_unsupported")
        distinct = bool(node.args.get("distinct"))
        parts: list[_Built] = []
        for side in (node.this, node.expression):
            parts.append(self.query(_unwrap(side), scope, depth + 1))
        flat: list[PlanNode] = []
        for part in parts:
            if isinstance(part.plan, Union) and part.plan.distinct == distinct:
                flat.extend(part.plan.inputs)
            else:
                flat.append(part.plan)
        widths = {len(part.columns or ()) for part in parts}
        if len(widths) != 1:
            raise SqlRefusedError("sql_unsupported")
        return _Built(Union(inputs=tuple(flat), distinct=distinct), parts[0].columns)

    def select(self, node: exp.Select, scope: dict[str, _Built], depth: int) -> _Built:
        for key, value in node.args.items():
            if value and key not in SELECT_ARGS:
                raise SqlRefusedError("sql_unsupported")
        distinct = node.args.get("distinct")
        if distinct is not None and distinct.args.get("on"):
            raise SqlRefusedError("sql_unsupported")
        source = self.source(node.args.get("from_"), scope, depth)
        plan = source.built.plan
        if node.args.get("where") is not None:
            predicate = self.expression(node.args["where"].this, source)
            plan = Filter(input=plan, predicate=predicate)
        group = node.args.get("group")
        items = list(node.expressions)
        if group is not None or any(_is_measure(item) for item in items):
            built = self.aggregate(plan, items, group, source)
        else:
            built = self.project(plan, items, source)
        plan = built.plan
        if distinct is not None:
            plan = Distinct(input=plan)
        assert built.columns is not None  # noqa: S101 - a projection names its columns
        if node.args.get("order") is not None:
            plan = Sort(input=plan, keys=self.keys(node.args["order"], built.columns, source))
        limit = self.limit(node)
        if limit is not None:
            plan = Limit(input=plan, count=limit[0], offset=limit[1])
        return _Built(plan, built.columns)

    # --- the source ------------------------------------------------------------------------

    def source(self, clause: Any | None, scope: dict[str, _Built], depth: int) -> _Source:
        if clause is None:
            raise SqlRefusedError("sql_unsupported")
        table = clause.this
        if isinstance(table, exp.Subquery):
            if any(value for key, value in table.args.items() if key not in {"this", "alias"}):
                raise SqlRefusedError("sql_unsupported")
            alias = table.args.get("alias")
            if alias is not None and alias.args.get("columns"):
                raise SqlRefusedError("sql_unsupported")
            built = self.query(_unwrap(table.this), scope, depth + 1)
            return _Source(built, _name(alias.this) if alias is not None else None)
        if not isinstance(table, exp.Table):
            if isinstance(table, exp.Func):
                raise _function_refusal(_function_name(table), table=True)
            raise SqlRefusedError("sql_unsupported")
        return self.table(table, scope)

    def check_name(self, table: exp.Table, name: str) -> None:
        """Refuse what is not the name of a dataset: other members, a schema, a catalogue."""
        for key, value in table.args.items():
            if value and key not in {"this", "alias", "db", "catalog"}:
                raise SqlRefusedError("sql_unsupported")
        schema, catalog = table.args.get("db"), table.args.get("catalog")
        if catalog is not None or (schema is not None and _name(schema) in SYSTEM_SCHEMAS):
            raise SqlRefusedError("sql_system_catalog")
        if schema is not None:
            raise SqlRefusedError("sql_unsupported")
        if name.startswith(SYSTEM_PREFIXES) or name in {"sqlite_master", "sqlite_schema"}:
            raise SqlRefusedError("sql_system_catalog")

    def table(self, table: exp.Table, scope: dict[str, _Built]) -> _Source:
        target = table.this
        if isinstance(target, exp.Func):
            raise _function_refusal(_function_name(target), table=True)
        if not isinstance(target, exp.Identifier):
            raise SqlRefusedError("sql_unsupported")
        self.check_name(table, _name(target))
        name = _name(target)
        alias = table.args.get("alias")
        if alias is not None and alias.args.get("columns"):
            raise SqlRefusedError("sql_unsupported")
        qualifier = _name(alias.this) if alias is not None else name
        if name in scope:
            return _Source(scope[name], qualifier)
        if name in self.placeholders:
            relation = self.placeholders[name]
            return _Source(_Built(relation.plan, relation.columns), qualifier)
        found = self.resolver(name)
        if found is None:
            raise SqlRefusedError("sql_unknown_dataset")
        return _Source(_Built(found.plan, found.columns), qualifier)

    # --- the select list -------------------------------------------------------------------

    def project(self, plan: PlanNode, items: list[Any], source: _Source) -> _Built:
        projected: list[ProjectItem] = []
        for item in items:
            projected.extend(self.item(item, source))
        names = [entry.alias for entry in projected]
        if len({name.lower() for name in names}) != len(names):
            raise SqlRefusedError("sql_unsupported")
        return _Built(Project(input=plan, items=tuple(projected)), tuple(names))

    def item(self, item: Any, source: _Source) -> list[ProjectItem]:
        star = self.star(item, source)
        if star is not None:
            return star
        if isinstance(item, exp.Alias):
            alias = str(item.alias)
            return [ProjectItem(expression=self.expression(item.this, source), alias=alias)]
        expression = self.expression(item, source)
        if not isinstance(expression, Column):
            raise SqlRefusedError("sql_alias_required")
        return [ProjectItem(expression=expression, alias=expression.name)]

    def star(self, item: Any, source: _Source) -> list[ProjectItem] | None:
        if isinstance(item, exp.Star):
            if item.args.get("except_") or item.args.get("replace") or item.args.get("rename"):
                raise SqlRefusedError("sql_unsupported")
        elif not (isinstance(item, exp.Column) and isinstance(item.this, exp.Star)):
            return None
        else:
            if item.args.get("table") is None or _name(item.args["table"]) != source.qualifier:
                raise SqlRefusedError("sql_unknown_column")
        columns = source.built.columns
        if columns is None:
            raise SqlRefusedError("sql_unknown_column")
        return [ProjectItem(expression=Column(name=name), alias=name) for name in columns]

    def aggregate(
        self,
        plan: PlanNode,
        items: list[Any],
        group: Any | None,
        source: _Source,
    ) -> _Built:
        keys = self.group_keys(group, source)
        measures: list[Measure] = []
        outputs: list[tuple[str, str]] = []  # (name in the aggregate, name in the result)
        for item in items:
            alias = str(item.alias) if isinstance(item, exp.Alias) else None
            body = item.this if isinstance(item, exp.Alias) else item
            if _is_measure(body):
                if alias is None:
                    raise SqlRefusedError("sql_alias_required")
                measures.append(self.measure(body, alias, source))
                outputs.append((alias, alias))
                continue
            column = self.expression(body, source)
            if not isinstance(column, Column) or column.name not in {k.name for k in keys}:
                raise SqlRefusedError("sql_unsupported")
            outputs.append((column.name, alias or column.name))
        if not measures:
            raise SqlRefusedError("sql_unsupported")
        names = [produced for _, produced in outputs]
        if len({name.lower() for name in names}) != len(names) or any(
            measure.alias.lower() in {key.name.lower() for key in keys} for measure in measures
        ):
            raise SqlRefusedError("sql_unsupported")
        aggregate = Aggregate(input=plan, group_by=tuple(keys), measures=tuple(measures))
        shaped = Project(
            input=aggregate,
            items=tuple(
                ProjectItem(expression=Column(name=made), alias=produced)
                for made, produced in outputs
            ),
        )
        return _Built(shaped, tuple(names))

    def group_keys(self, group: Any | None, source: _Source) -> list[Column]:
        if group is None:
            return []
        if group.args.get("all") or any(
            key != "expressions" and value for key, value in group.args.items()
        ):
            raise SqlRefusedError("sql_unsupported")
        keys: list[Column] = []
        for entry in group.expressions:
            column = self.expression(entry, source)
            if not isinstance(column, Column):
                raise SqlRefusedError("sql_unsupported")
            keys.append(column)
        return keys

    def measure(self, node: Any, alias: str, source: _Source) -> Measure:
        function = MEASURES[type(node)]
        argument = node.this
        if isinstance(argument, exp.Star):
            if function != "count":
                raise SqlRefusedError("sql_unsupported")
            return Measure(function="count", alias=alias)
        if isinstance(argument, exp.Distinct) or node.args.get("expressions"):
            raise SqlRefusedError("sql_unsupported")
        return Measure(function=function, argument=self.expression(argument, source), alias=alias)  # type: ignore[arg-type]

    # --- order and limit -------------------------------------------------------------------

    def keys(self, order: Any, outputs: tuple[str, ...], source: _Source) -> tuple[SortKey, ...]:
        if any(key != "expressions" and value for key, value in order.args.items()):
            raise SqlRefusedError("sql_unsupported")
        found: list[SortKey] = []
        by_name = {name.lower(): name for name in outputs}
        for entry in order.expressions:
            if not isinstance(entry, exp.Ordered) or entry.args.get("with_fill"):
                raise SqlRefusedError("sql_unsupported")
            column = entry.this
            if not isinstance(column, exp.Column) or isinstance(column.this, exp.Star):
                raise SqlRefusedError("sql_unsupported")
            # A qualified key names a column of the source, which an alias of the result may
            # shadow: it is refused rather than read as the alias.
            if column.args.get("table") or column.args.get("db") or column.args.get("catalog"):
                raise SqlRefusedError("sql_unsupported")
            name = by_name.get(_name(column.this).lower())
            # Only the columns of the result: the sort comes after the projection.
            if name is None:
                raise SqlRefusedError("sql_unsupported")
            found.append(
                SortKey(
                    expression=Column(name=name),
                    descending=bool(entry.args.get("desc")),
                    nulls_last=not entry.args.get("nulls_first"),
                )
            )
        return tuple(found)

    def limit(self, node: exp.Select) -> tuple[int, int] | None:
        limit, offset = node.args.get("limit"), node.args.get("offset")
        if limit is None:
            if offset is not None:
                raise SqlRefusedError("sql_unsupported")
            return None
        # Only `LIMIT n [OFFSET m]`: not a percentage, a ties clause or a `ROWS` keyword, and no
        # offset carried by the limit itself (the MySQL `LIMIT m, n`, which DuckDB refuses).
        if not isinstance(limit, exp.Limit) or any(
            key != "expression" and value for key, value in limit.args.items()
        ):
            raise SqlRefusedError("sql_unsupported")
        if offset is not None and (
            not isinstance(offset, exp.Offset)
            or any(key != "expression" and value for key, value in offset.args.items())
        ):
            raise SqlRefusedError("sql_unsupported")
        return _count(limit.args.get("expression")), (
            _count(offset.args.get("expression")) if offset is not None else 0
        )

    # --- expressions -----------------------------------------------------------------------

    def qualifier(self, column: exp.Column, source: _Source) -> None:
        table = column.args.get("table")
        if column.args.get("db") or column.args.get("catalog"):
            raise SqlRefusedError("sql_unsupported")
        if table is not None and _name(table) != source.qualifier:
            raise SqlRefusedError("sql_unknown_column")

    def expression(self, node: Any, source: _Source) -> PlanExpression:
        if isinstance(node, exp.Paren):
            return self.expression(node.this, source)
        if isinstance(node, exp.Column):
            return self.column(node, source)
        if isinstance(node, exp.Literal | exp.Boolean | exp.Null | exp.Neg):
            return _literal(node)
        if type(node) in COMPARES:
            return Compare(
                op=COMPARES[type(node)],  # type: ignore[arg-type]
                left=self.expression(node.this, source),
                right=self.expression(node.expression, source),
            )
        if isinstance(node, exp.And | exp.Or):
            return self.logic(node, source)
        if isinstance(node, exp.Not):
            return Not(operand=self.expression(node.this, source))
        if isinstance(node, exp.Is | exp.In):
            return self.test(node, source)
        if isinstance(node, exp.Between):
            return self.between(node, source)
        raise _refusal_of(node)

    def test(self, node: exp.Is | exp.In, source: _Source) -> PlanExpression:
        if isinstance(node, exp.In):
            return self.members(node, source)
        if not isinstance(node.expression, exp.Null):
            raise SqlRefusedError("sql_unsupported")
        return IsNull(operand=self.expression(node.this, source))

    def between(self, node: exp.Between, source: _Source) -> PlanExpression:
        value = self.expression(node.this, source)
        low = self.expression(node.args["low"], source)
        high = self.expression(node.args["high"], source)
        return And(
            operands=(
                Compare(op="ge", left=value, right=low),
                Compare(op="le", left=value, right=high),
            )
        )

    def column(self, node: exp.Column, source: _Source) -> Column:
        if isinstance(node.this, exp.Star):
            raise SqlRefusedError("sql_unsupported")
        self.qualifier(node, source)
        name = _name(node.this)
        known = source.built.columns
        if known is None:
            return Column(name=str(node.this.name))
        matches = [column for column in known if column.lower() == name.lower()]
        if len(matches) != 1:
            raise SqlRefusedError("sql_unknown_column")
        return Column(name=matches[0])

    def logic(self, node: exp.And | exp.Or, source: _Source) -> PlanExpression:
        kind = type(node)
        operands: list[PlanExpression] = []
        pending: list[Any] = [node]
        # Iterative: a long chain of ANDs must not be a deep recursion.
        while pending:
            current = pending.pop()
            if type(current) is kind:
                pending.extend([current.expression, current.this])
            else:
                operands.append(self.expression(current, source))
        return And(operands=tuple(operands)) if kind is exp.And else Or(operands=tuple(operands))

    def members(self, node: exp.In, source: _Source) -> PlanExpression:
        if node.args.get("query") or node.args.get("unnest") or node.args.get("field"):
            raise SqlRefusedError("sql_unsupported")
        value = self.expression(node.this, source)
        values = [_literal(entry) for entry in node.expressions]
        if not values:
            raise SqlRefusedError("sql_unsupported")
        tests = tuple(Compare(op="eq", left=value, right=item) for item in values)
        return tests[0] if len(tests) == 1 else Or(operands=tests)


@dataclass(frozen=True)
class _Source:
    built: _Built
    qualifier: str | None


def _refusal_of(node: Any) -> SqlRefusedError:
    """Why an expression with no node of the plan is refused."""
    if isinstance(node, exp.Func) and not isinstance(node, _CONSTRUCTS):
        return _function_refusal(_function_name(node))
    return SqlRefusedError("sql_unsupported")


def _unwrap(node: Any) -> Any:
    while isinstance(node, exp.Subquery) and not node.args.get("alias"):
        node = node.this
    return node


def _is_measure(node: Any) -> bool:
    body = node.this if isinstance(node, exp.Alias) else node
    return type(body) in MEASURES


def _count(node: Any | None) -> int:
    if not isinstance(node, exp.Literal) or node.is_string:
        raise SqlRefusedError("sql_unsupported")
    try:
        value = int(node.this)
    except ValueError:
        raise SqlRefusedError("sql_unsupported") from None
    if not 0 <= value <= MAX_INT:
        raise SqlRefusedError("sql_unsupported")
    return value


def _literal(node: Any) -> Literal:
    if isinstance(node, exp.Boolean):
        return Literal(value=bool(node.this))
    if isinstance(node, exp.Null):
        return Literal(value=None)
    if isinstance(node, exp.Neg):
        inner = node.this
        if not isinstance(inner, exp.Literal) or inner.is_string:
            raise SqlRefusedError("sql_unsupported")
        found = _literal(inner).value
        assert isinstance(found, int | float)  # noqa: S101 - a numeric literal
        return Literal(value=-found)
    if not isinstance(node, exp.Literal):
        raise SqlRefusedError("sql_unsupported")
    if node.is_string:
        return Literal(value=str(node.this))
    return Literal(value=_number(str(node.this)))


def _number(text: str) -> int | float:
    try:
        value: int | float = int(text) if text.isdigit() else float(text)
    except ValueError:
        raise SqlRefusedError("sql_unsupported") from None
    if isinstance(value, int) and value > MAX_INT:
        raise SqlRefusedError("sql_unsupported")
    if isinstance(value, float) and not math.isfinite(value):
        raise SqlRefusedError("sql_unsupported")
    return value
