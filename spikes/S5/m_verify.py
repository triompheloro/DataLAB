# SPDX-License-Identifier: AGPL-3.0-or-later
# ruff: noqa: C901
# Justification: C901 - canon_sql is one dispatch over the kinds of syntax-tree node
"""Technique "verify": the syntax-tree matcher, then a check by regeneration.

The parameters read by the tree matcher are put back through the generator. The edited code and
the regenerated code are both reduced to a canonical tree (comments gone, redundant parentheses
gone, AND/OR operands, GROUP BY items, ON conjuncts, keyword arguments and independent statements
sorted, table aliases replaced by their role), and the code is accepted only if the two are equal.
This catches anything the pattern matcher did not look at.
"""

import ast
from typing import Any

import m_ast
from common import NoMatch, parse_select, refuse
from gen import generate
from sqlglot import exp


def canon_sql(node: Any, roles: dict[str, str]) -> Any:
    if isinstance(node, list):
        return [canon_sql(n, roles) for n in node]
    if not isinstance(node, exp.Expression):
        return node
    if isinstance(node, exp.Paren):
        return canon_sql(node.this, roles)
    if isinstance(node, (exp.And, exp.Or)):
        operands = [canon_sql(o, roles) for o in m_ast.flatten(node, type(node))]
        return (type(node).__name__, sorted(operands, key=repr))
    if isinstance(node, exp.EQ):
        return ("EQ", sorted([canon_sql(node.left, roles), canon_sql(node.right, roles)], key=repr))
    if isinstance(node, exp.Column):
        table = node.args.get("table")
        role = (roles.get(str(table.this)) or None) if table is not None else None
        return ("Column", role, canon_sql(node.this, roles))
    if isinstance(node, exp.Identifier):
        return ("Identifier", node.this, bool(node.args.get("quoted")))
    if isinstance(node, exp.Table):
        return ("Table", str(node.this.this))
    if isinstance(node, exp.Case):
        default = node.args.get("default")
        args = {k: v for k, v in node.args.items() if k != "default"}
        return (
            "Case",
            canon_args(args, roles),
            None if isinstance(default, exp.Null) else canon_sql(default, roles),
        )
    if isinstance(node, exp.Join):
        side, kind = node.args.get("side"), node.args.get("kind")
        label = side or ("INNER" if kind in (None, "INNER") else kind)
        rest = {k: v for k, v in node.args.items() if k not in ("side", "kind")}
        return ("Join", label, canon_args(rest, roles))
    if isinstance(node, exp.Group):
        return (
            "Group",
            sorted(map(repr, canon_sql(node.expressions, roles))),
            canon_args({k: v for k, v in node.args.items() if k != "expressions"}, roles),
        )
    return (
        type(node).__name__,
        canon_args(node.args, roles),
        node.is_string if isinstance(node, exp.Literal) else None,
    )


def canon_args(args: dict[str, Any], roles: dict[str, str]) -> Any:
    return sorted(
        (k, canon_sql(v, roles)) for k, v in args.items() if v not in (None, [], False, "")
    )


def roles_of(select: exp.Select) -> dict[str, str]:
    """Table alias to role: l and r in a join, nothing (the qualifier is dropped) otherwise."""
    tables = [select.args["from_"].this] + [j.this for j in select.args.get("joins") or []]
    joined = len(tables) > 1
    out: dict[str, str] = {}
    for table, role in zip(tables, ("l", "r", "x", "y"), strict=False):
        alias = table.args.get("alias") if isinstance(table, exp.Table) else None
        if alias is not None:
            out[str(alias.this)] = role if joined else ""
    return out


def sql_canon(code: str, context: dict[str, Any]) -> Any:
    select = parse_select(code, context)
    roles = roles_of(select)
    clean = select.copy()
    for table in clean.find_all(exp.Table):
        table.set("alias", None)
    return canon_sql(clean, roles)


class SortKeywords(ast.NodeTransformer):
    def visit_Call(self, node: ast.Call) -> ast.AST:
        self.generic_visit(node)
        node.keywords.sort(key=lambda k: k.arg or "")
        return node


def py_canon(step_type: str, code: str) -> Any:
    body = [SortKeywords().visit(s) for s in ast.parse(code).body]
    dumps = [ast.dump(s, annotate_fields=False) for s in body]
    if step_type == "ml.impute":
        return dumps[:1], sorted(dumps[1:])
    return sorted(dumps[:2]), dumps[2:]


def canon(step_type: str, code: str, context: dict[str, Any]) -> Any:
    if step_type in m_ast.SQL_MATCHERS:
        return sql_canon(code, context)
    return py_canon(step_type, code)


def match(step_type: str, code: str, context: dict[str, Any]) -> dict[str, Any]:
    params = m_ast.match(step_type, code, context)
    try:
        regenerated = generate(step_type, params, context)
        same = canon(step_type, code, context) == canon(step_type, regenerated, context)
    except (KeyError, TypeError, ValueError, IndexError, AttributeError) as error:
        raise refuse(f"verification: {type(error).__name__}") from error
    if not same:
        raise refuse("the code differs from what the parameters generate")
    return params


__all__ = ["NoMatch", "match"]
