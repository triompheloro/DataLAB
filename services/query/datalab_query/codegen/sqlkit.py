# SPDX-License-Identifier: AGPL-3.0-or-later
"""SQL for the generators and matchers of step types (steps.md, "Generation and matching";
WP-M2-24; FR-CODE-001 to -003, -005).

Generation: names exactly as typed (`ident`), constants as SQL text (`literal`), one clause per
line in a fixed layout (`select`): the same parameters give the same bytes. Matching: the code is
parsed once by SQLGlot with the names of the inputs replaced by identifiers (`parse_select`), the
helpers read a quoted name, a constant or a column off the tree and refuse everything else, and
`canonical` reduces a tree to the form two pieces of code are compared by.

Nothing here executes a text: a statement is parsed, never run.
"""

import math
from collections.abc import Iterable, Mapping, Sequence
from functools import lru_cache
from typing import Any, Final

import sqlglot
from sqlglot import TokenType, exp

from datalab_query.codegen.context import Context
from datalab_query.codegen.errors import NoMatch, refuse
from datalab_query.guard.parse_gate import too_many_comments
from datalab_query.guard.text import MAX_CHARS, TextRefusedError, UnknownInputError, scan

# What an identifier made of an input's name looks like inside the parser. A name of this shape in
# the code, outside the braces, would be taken for an input, so the code is refused instead.
PLACEHOLDER_PREFIX: Final = "__in_"
LINE_WIDTH: Final = 80
SQL_OPERATORS: Final = {"eq": "=", "ne": "<>", "gt": ">", "ge": ">=", "lt": "<", "le": "<="}


# --- Generation -------------------------------------------------------------------------------


def ident(name: str) -> str:
    """A name exactly as typed, double-quoted (a quote inside is doubled)."""
    return '"' + name.replace('"', '""') + '"'


def literal(value: bool | int | float | str) -> str:
    """A constant as SQL text. Numbers keep their form (`1e-05`, `100.0`), a string is single
    quoted with its quotes doubled."""
    if isinstance(value, bool):
        raise TypeError("a boolean is not a constant of the generated SQL")
    if isinstance(value, str):
        return "'" + value.replace("'", "''") + "'"
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("a number that is not finite is not a constant of the generated SQL")
    return repr(value)


def reference(name: str) -> str:
    """An input as the code names it: `{input}`."""
    return "{" + name + "}"


def select(
    items: Sequence[str],
    source: str,
    *,
    joins: Sequence[str] = (),
    where: str | None = None,
    group_by: Sequence[str] = (),
) -> str:
    """One SELECT in the fixed layout: the list on one line when it fits in 80 characters and
    one item per line otherwise, then FROM, each join, WHERE and GROUP BY, one clause per line."""
    keyword = "SELECT"
    one = keyword + " " + ", ".join(items)
    head = one if len(one) <= LINE_WIDTH else keyword + "\n  " + ",\n  ".join(items)
    lines = [head, f"FROM {source}", *joins]
    if where is not None:
        lines.append(f"WHERE {where}")
    if group_by:
        lines.append("GROUP BY " + ", ".join(group_by))
    return "\n".join(lines)


def finish(sql: str) -> str:
    """The code of a generator, made final: line ends as `\\n`, no trailing space, no blank line
    at either end. A generator that wrote anything the parser cannot read, or an internal
    identifier, is a defect of the generator."""
    text = "\n".join(line.rstrip() for line in sql.replace("\r\n", "\n").split("\n")).strip("\n")
    if PLACEHOLDER_PREFIX in text:
        raise ValueError("generated code holds an internal identifier")
    return text


# --- Parsing ----------------------------------------------------------------------------------


def placeholders(context: Context) -> dict[str, str]:
    """`{reference}` to the identifier the parser sees in its place."""
    return {name: f"{PLACEHOLDER_PREFIX}{name}__" for name in context.references}


def parse_select(code: str, context: Context) -> exp.Select:
    """A copy of the parsed statement (see `_parsed`): the same text is read by the matcher and
    by the canonical form of both sides, and a parse is the dearest step."""
    return _parsed(code, tuple(placeholders(context).items())).copy()


@lru_cache(maxsize=16)
def _parsed(code: str, inputs: tuple[tuple[str, str], ...]) -> exp.Select:
    """The single SELECT of the code, or a refusal: too long, characters that are not allowed,
    an input the step does not have, a syntax error, several statements, not a SELECT."""
    if len(code) > MAX_CHARS or too_many_comments(code):
        raise refuse("sql_too_large")
    if PLACEHOLDER_PREFIX in code:
        raise refuse("reserved_name")
    try:
        text = scan(code, dict(inputs))
    except TextRefusedError as refused:
        raise refuse(refused.reason) from None
    except UnknownInputError:
        raise refuse("sql_unknown_input") from None
    try:
        statements = [s for s in sqlglot.parse(text, read="duckdb") if s is not None]
    except sqlglot.errors.SqlglotError, RecursionError:
        raise refuse("sql_syntax") from None
    if len(statements) != 1:
        raise refuse("sql_multiple_statements")
    if not isinstance(statements[0], exp.Select):
        raise refuse("sql_not_a_select")
    _no_dropped_plus(text, statements[0])
    return statements[0]


def _no_dropped_plus(text: str, tree: exp.Expr) -> None:
    """SQLGlot reads a unary plus (`GROUP BY + "a"`, `= + 'x'`) as nothing, though the engine
    reads an operator that can change the result or refuse the statement. Every `+` must be the
    operator of an addition in the tree; a text that has another one is refused."""
    try:
        tokens = sqlglot.tokenize(text, read="duckdb")
    except sqlglot.errors.SqlglotError:
        raise refuse("sql_syntax") from None
    pluses = sum(1 for token in tokens if token.token_type == TokenType.PLUS)
    if pluses != len(list(tree.find_all(exp.Add))):
        raise refuse("unary_plus")


def only_clauses(node: exp.Expr, allowed: Iterable[str]) -> None:
    """Refuse a statement with a clause the step type does not name (ORDER BY, LIMIT, HAVING...)."""
    wanted = set(allowed)
    for key, value in node.args.items():
        if key not in wanted and value:
            raise refuse("unexpected_clause")


def unwrap(node: exp.Expr) -> exp.Expr:
    """The expression without the parentheses around it."""
    while isinstance(node, exp.Paren):
        node = node.this
    return node


def flatten(node: exp.Expr, kind: type[exp.Expr]) -> list[exp.Expr]:
    """The operands of nested `kind` (AND, OR) as one list, parentheses removed."""
    node = unwrap(node)
    if isinstance(node, kind):
        return flatten(node.args["this"], kind) + flatten(node.args["expression"], kind)
    return [node]


def identifier_text(node: exp.Expr | None) -> str:
    if not isinstance(node, exp.Identifier):
        raise refuse("not_an_identifier")
    return str(node.this)


def quoted_name(node: exp.Expr | None) -> str:
    """The text of a double-quoted identifier; an unquoted name is a refusal (it would be
    folded by the engine, which the parameters do not say)."""
    if not isinstance(node, exp.Identifier) or not node.args.get("quoted"):
        raise refuse("unquoted_name")
    return str(node.this)


def qualified_column(node: exp.Expr, qualifiers: Iterable[str] = ()) -> tuple[str | None, str]:
    """A quoted column as (qualifier, name). Only a name and a qualifier are allowed on a column:
    anything else attached to it (a database, a catalog, an outer-join mark) is a refusal."""
    if not isinstance(node, exp.Column) or any(
        value for key, value in node.args.items() if key not in ("this", "table")
    ):
        raise refuse("not_a_column")
    qualifier = node.args.get("table")
    found = None if qualifier is None else identifier_text(qualifier)
    if found is not None and found not in set(qualifiers):
        raise refuse("unknown_qualifier")
    return found, quoted_name(node.this)


def column(node: exp.Expr, qualifiers: Iterable[str] = ()) -> str:
    """The name of a quoted column, bare or qualified by one of the table aliases given."""
    return qualified_column(node, qualifiers)[1]


def number(node: exp.Literal, negative: bool) -> int | float:
    text = str(node.this)
    value: int | float = int(text) if text.isdigit() else float(text)
    return -value if negative else value


def value_of(node: exp.Expr) -> int | float | str:
    """A constant of the code: a number (an integer stays an integer), a negative number or a
    string; anything else is a refusal."""
    if isinstance(node, exp.Neg) and isinstance(node.this, exp.Literal):
        if node.this.is_string:
            raise refuse("not_a_constant")
        return number(node.this, True)
    if not isinstance(node, exp.Literal):
        raise refuse("not_a_constant")
    return str(node.this) if node.is_string else number(node, False)


def from_input(select_: exp.Select, context: Context, index: int = 0) -> set[str]:
    """Check the FROM of a statement (`index` 0) is the input the code names `{reference}`, bare
    or with an alias, and return the aliases it gives."""
    source = select_.args.get("from_")
    table = source.this if source is not None else None
    return input_table(table, context, index)


def input_table(table: exp.Expr | None, context: Context, index: int) -> set[str]:
    """Check that `table` is the input the code names `{reference}`, with nothing attached to it
    but a bare alias (an allow-list: a column list `AS t("x")`, a sample, a pivot, a version, a
    lateral, a hint are all refused, for they change what the table is), and return the alias."""
    if not isinstance(table, exp.Table) or any(
        value for key, value in table.args.items() if key not in ("this", "alias")
    ):
        raise refuse("unexpected_source")
    if str(table.this.this) != placeholders(context).get(context.references[index]):
        raise refuse("other_input")
    alias = table.args.get("alias")
    if alias is None:
        return set()
    if not isinstance(alias, exp.TableAlias) or any(
        value for key, value in alias.args.items() if key != "this"
    ):
        raise refuse("unexpected_source")
    return {identifier_text(alias.this)}


# --- Canonical form ---------------------------------------------------------------------------

_BLANK: Final[tuple[Any, ...]] = (None, [], False, "")


def canonical(code: str, context: Context) -> Any:
    """The canonical form of a SELECT: what stays the same through formatting, comments, the case
    of keywords, redundant parentheses, the order of the operands of AND, OR and `=`, the order of
    the GROUP BY items, `INNER JOIN` for `JOIN` and the aliases of the tables (replaced by their
    role: left, right). Two pieces of code with the same canonical form do the same thing."""
    found = parse_select(code, context)
    roles = _roles(found)
    return _canon(found, roles)


def _roles(found: exp.Select) -> dict[str, str]:
    source = found.args.get("from_")
    tables = ([source.this] if source is not None else []) + [
        join.this for join in found.args.get("joins") or []
    ]
    joined = len(tables) > 1
    roles: dict[str, str] = {}
    for table, role in zip(tables, ("l", "r", "x", "y"), strict=False):
        alias = table.args.get("alias") if isinstance(table, exp.Table) else None
        if alias is not None:
            roles[str(alias.this)] = role if joined else ""
    return roles


def _canon(node: Any, roles: Mapping[str, str]) -> Any:
    if isinstance(node, list):
        return [_canon(item, roles) for item in node]
    if not isinstance(node, exp.Expr):
        return node
    if isinstance(node, exp.Paren):
        return _canon(node.this, roles)
    if isinstance(node, (exp.And, exp.Or)):
        operands = [_canon(item, roles) for item in flatten(node, type(node))]
        return (type(node).__name__, sorted(operands, key=repr))
    if isinstance(node, (exp.EQ, exp.NEQ)):
        sides = [_canon(node.left, roles), _canon(node.right, roles)]
        return (type(node).__name__, sorted(sides, key=repr))
    if isinstance(node, exp.Column):
        table = node.args.get("table")
        role = (roles.get(str(table.this)) or None) if table is not None else None
        rest = {key: value for key, value in node.args.items() if key not in ("this", "table")}
        return ("Column", role, _canon(node.this, roles), _canon_args(rest, roles))
    if isinstance(node, exp.Identifier):
        return ("Identifier", node.this, bool(node.args.get("quoted")))
    if isinstance(node, exp.Table):
        # Everything attached to a table counts, but the name of its alias (a role stands for
        # it): a column list, a sample, a pivot, a version.
        alias = node.args.get("alias")
        rest = {key: value for key, value in node.args.items() if key not in ("this", "alias")}
        columns = alias.args.get("columns") if alias is not None else None
        return ("Table", str(node.this.this), _canon_args(rest, roles), _canon(columns, roles))
    return _canon_clause(node, roles)


def _canon_clause(node: exp.Expr, roles: Mapping[str, str]) -> Any:
    if isinstance(node, exp.Case):
        default = node.args.get("default")
        rest = {key: value for key, value in node.args.items() if key != "default"}
        return (
            "Case",
            _canon_args(rest, roles),
            None if isinstance(default, exp.Null) else _canon(default, roles),
        )
    if isinstance(node, exp.Join):
        side, kind = node.args.get("side"), node.args.get("kind")
        label = side or ("INNER" if kind in (None, "INNER") else kind)
        rest = {key: value for key, value in node.args.items() if key not in ("side", "kind")}
        return ("Join", label, _canon_args(rest, roles))
    if isinstance(node, exp.Group):
        rest = {key: value for key, value in node.args.items() if key != "expressions"}
        return (
            "Group",
            sorted(map(repr, _canon(node.expressions, roles))),
            _canon_args(rest, roles),
        )
    return (
        type(node).__name__,
        _canon_args(node.args, roles),
        node.is_string if isinstance(node, exp.Literal) else None,
    )


def _canon_args(args: Mapping[str, Any], roles: Mapping[str, str]) -> Any:
    return sorted((key, _canon(value, roles)) for key, value in args.items() if value not in _BLANK)


__all__ = [
    "NoMatch",
    "canonical",
    "column",
    "finish",
    "flatten",
    "from_input",
    "ident",
    "input_table",
    "literal",
    "number",
    "only_clauses",
    "parse_select",
    "qualified_column",
    "quoted_name",
    "reference",
    "select",
    "unwrap",
    "value_of",
]
