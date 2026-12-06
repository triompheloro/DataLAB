# SPDX-License-Identifier: AGPL-3.0-or-later
# Justification: C901 - a matcher is one walk over the shapes of its step type's grammar
"""Fixture step types for SQL: the shapes the S5 spike covered (a filter on a condition tree, a
group with aggregates, a join of two inputs and a pivot by conditional aggregation), built in code
for the tests of the engine and of the kit. They are test material only: the real step types are
WP-M2-10 to -12 and live in `steps/`.

Each has a parameter schema, the invariants a schema cannot state, a generator, a matcher built on
`sqlkit`, and (the filter and the group) a plan builder, so that the equivalence test has a plan
node to compare the generated SQL with.
"""

from collections.abc import Mapping, Sequence
from typing import Any, Final

from sqlglot import exp

from datalab_query.codegen import sqlkit
from datalab_query.codegen.context import Context
from datalab_query.codegen.errors import refuse
from datalab_query.planner import plan as nodes
from datalab_query.planner.steptypes import PlanContext, Problem, StepType

SCHEMA: Final = "https://json-schema.org/draft/2020-12/schema"
NAME: Final = {"type": "string", "minLength": 1, "maxLength": 1000}
SCALAR: Final = {"type": ["integer", "number", "string"], "maxLength": 1000}
COMPARISONS: Final[dict[type[exp.Expr], str]] = {
    exp.EQ: "eq", exp.NEQ: "ne", exp.GT: "gt", exp.GTE: "ge", exp.LT: "lt", exp.LTE: "le",
}  # fmt: skip
AGGREGATES: Final[dict[type[exp.Expr], str]] = {
    exp.Sum: "sum", exp.Avg: "avg", exp.Min: "min", exp.Max: "max", exp.Count: "count",
}  # fmt: skip
FUNCTIONS: Final = {"sum": "SUM", "avg": "AVG", "min": "MIN", "max": "MAX", "count": "COUNT"}


def _is_scalar(value: Any) -> bool:
    return type(value) in (int, float, str)


# --- fixture.filter ---------------------------------------------------------------------------

FILTER_SCHEMA: Final[dict[str, Any]] = {
    "$schema": SCHEMA,
    "type": "object",
    "properties": {"condition": {"$ref": "#/$defs/condition"}},
    "required": ["condition"],
    "additionalProperties": False,
    "$defs": {
        "condition": {
            "oneOf": [
                {
                    "type": "object",
                    "properties": {
                        "field": NAME,
                        "op": {"enum": ["eq", "ne", "gt", "ge", "lt", "le"]},
                        "value": SCALAR,
                    },
                    "required": ["field", "op", "value"],
                    "additionalProperties": False,
                },
                {
                    "type": "object",
                    "properties": {
                        "field": NAME,
                        "op": {"const": "in"},
                        "value": {"type": "array", "minItems": 1, "maxItems": 100, "items": SCALAR},
                    },
                    "required": ["field", "op", "value"],
                    "additionalProperties": False,
                },
                {
                    "type": "object",
                    "properties": {"field": NAME, "op": {"enum": ["is_null", "not_null"]}},
                    "required": ["field", "op"],
                    "additionalProperties": False,
                },
                {
                    "type": "object",
                    "properties": {"all": {"$ref": "#/$defs/children"}},
                    "required": ["all"],
                    "additionalProperties": False,
                },
                {
                    "type": "object",
                    "properties": {"any": {"$ref": "#/$defs/children"}},
                    "required": ["any"],
                    "additionalProperties": False,
                },
            ]
        },
        "children": {
            "type": "array",
            "minItems": 2,
            "maxItems": 50,
            "items": {"$ref": "#/$defs/condition"},
        },
    },
}


def _filter_problems(node: Mapping[str, Any], parent: str | None, path: str) -> list[Problem]:
    for word in ("all", "any"):
        if word in node:
            found = [Problem(path, "invalid_combination")] if word == parent else []
            for index, child in enumerate(node[word]):
                found += _filter_problems(child, word, f"{path}/{word}/{index}")
            return found
    value = node.get("value")
    kinds_ok = (
        all(map(_is_scalar, value or ())) if node["op"] == "in" else _is_scalar(value)
    ) or node["op"] in ("is_null", "not_null")
    return [] if kinds_ok else [Problem(path + "/value", "wrong_type")]


def filter_validate(params: Mapping[str, Any]) -> list[Problem]:
    return _filter_problems(params["condition"], None, "/params/condition")[:50]


def _condition_text(node: Mapping[str, Any], top: bool = True) -> str:
    for word, joiner in (("all", " AND "), ("any", " OR ")):
        if word in node:
            text = joiner.join(_condition_text(child, top=False) for child in node[word])
            return text if top else f"({text})"
    name, op = sqlkit.ident(node["field"]), node["op"]
    if op == "is_null":
        return f"{name} IS NULL"
    if op == "not_null":
        return f"{name} IS NOT NULL"
    if op == "in":
        return f"{name} IN ({', '.join(sqlkit.literal(v) for v in node['value'])})"
    return f"{name} {sqlkit.SQL_OPERATORS[op]} {sqlkit.literal(node['value'])}"


def filter_generate(params: Mapping[str, Any], context: Context) -> str:
    source = sqlkit.reference(context.references[0])
    return sqlkit.select(["*"], source, where=_condition_text(params["condition"]))


def _leaf(node: exp.Expr, tables: set[str]) -> dict[str, Any]:
    if isinstance(node, exp.Not) and isinstance(node.this, exp.Is):
        inner = node.this
        if not isinstance(inner.expression, exp.Null):
            raise refuse("not_a_comparison")
        return {"field": sqlkit.column(inner.this, tables), "op": "not_null"}
    if isinstance(node, exp.Is):
        if not isinstance(node.expression, exp.Null):
            raise refuse("not_a_comparison")
        return {"field": sqlkit.column(node.this, tables), "op": "is_null"}
    if isinstance(node, exp.In):
        if node.args.get("query") or node.args.get("unnest") or not node.expressions:
            raise refuse("not_a_comparison")
        values = [sqlkit.value_of(v) for v in node.expressions]
        return {"field": sqlkit.column(node.this, tables), "op": "in", "value": values}
    op = COMPARISONS.get(type(node))
    if op is None:
        raise refuse("not_a_comparison")
    return {
        "field": sqlkit.column(node.args["this"], tables),
        "op": op,
        "value": sqlkit.value_of(node.args["expression"]),
    }


def _condition(node: exp.Expr, tables: set[str]) -> dict[str, Any]:
    node = sqlkit.unwrap(node)
    for kind, word in ((exp.And, "all"), (exp.Or, "any")):
        if isinstance(node, kind):
            return {word: [_condition(c, tables) for c in sqlkit.flatten(node, kind)]}
    return _leaf(node, tables)


def filter_match(code: str, context: Context) -> dict[str, Any]:
    found = sqlkit.parse_select(code, context)
    sqlkit.only_clauses(found, {"expressions", "from_", "where"})
    tables = sqlkit.from_input(found, context)
    if len(found.expressions) != 1 or not isinstance(found.expressions[0], exp.Star):
        raise refuse("not_select_star")
    where = found.args.get("where")
    if where is None:
        raise refuse("no_where")
    return {"condition": _condition(where.this, tables)}


def _expression(node: Mapping[str, Any]) -> nodes.Expression:
    for word, kind in (("all", nodes.And), ("any", nodes.Or)):
        if word in node:
            return kind(operands=tuple(_expression(child) for child in node[word]))
    field = nodes.Column(name=node["field"])
    op = node["op"]
    if op == "is_null":
        return nodes.IsNull(operand=field)
    if op == "not_null":
        return nodes.Not(operand=nodes.IsNull(operand=field))
    if op == "in":
        return nodes.Or(
            operands=tuple(
                nodes.Compare(op="eq", left=field, right=nodes.Literal(value=v))
                for v in node["value"]
            )
        )
    return nodes.Compare(op=op, left=field, right=nodes.Literal(value=node["value"]))


def filter_plan(
    params: Mapping[str, Any], inputs: Sequence[nodes.PlanNode], context: PlanContext
) -> nodes.PlanNode:
    return nodes.Filter(input=inputs[0], predicate=_expression(params["condition"]))


# --- fixture.group ----------------------------------------------------------------------------

GROUP_SCHEMA: Final[dict[str, Any]] = {
    "$schema": SCHEMA,
    "type": "object",
    "properties": {
        "by": {"type": "array", "minItems": 1, "maxItems": 50, "items": NAME},
        "aggs": {
            "type": "array",
            "minItems": 1,
            "maxItems": 50,
            "items": {
                "type": "object",
                "properties": {
                    "column": {"anyOf": [NAME, {"type": "null"}]},
                    "func": {"enum": ["sum", "avg", "min", "max", "count", "count_distinct"]},
                    "as": NAME,
                },
                "required": ["column", "func", "as"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["by", "aggs"],
    "additionalProperties": False,
}


def group_validate(params: Mapping[str, Any]) -> list[Problem]:
    found: list[Problem] = []
    if len(set(params["by"])) != len(params["by"]):
        found.append(Problem("/params/by", "not_distinct"))
    aliases = [a["as"] for a in params["aggs"]]
    if len(set(aliases)) != len(aliases) or set(aliases) & set(params["by"]):
        found.append(Problem("/params/aggs", "not_distinct"))
    for index, agg in enumerate(params["aggs"]):
        if agg["column"] is None and agg["func"] != "count":
            found.append(Problem(f"/params/aggs/{index}/column", "missing"))
    return found


def _aggregate(agg: Mapping[str, Any]) -> str:
    if agg["func"] == "count_distinct":
        return f"COUNT(DISTINCT {sqlkit.ident(agg['column'])})"
    argument = "*" if agg["column"] is None else sqlkit.ident(agg["column"])
    return f"{FUNCTIONS[agg['func']]}({argument})"


def group_generate(params: Mapping[str, Any], context: Context) -> str:
    keys = [sqlkit.ident(c) for c in params["by"]]
    aggs = [f"{_aggregate(a)} AS {sqlkit.ident(a['as'])}" for a in params["aggs"]]
    return sqlkit.select([*keys, *aggs], sqlkit.reference(context.references[0]), group_by=keys)


def _read_aggregate(node: exp.Expr, tables: set[str]) -> tuple[str | None, str]:
    func = AGGREGATES.get(type(node))
    if func is None:
        raise refuse("not_an_aggregate")
    argument = node.this
    if node.args.get("filter") or node.args.get("over") or node.args.get("order"):
        raise refuse("aggregate_option")
    if isinstance(argument, exp.Star):
        if func != "count":
            raise refuse("star_outside_count")
        return None, func
    if isinstance(argument, exp.Distinct):
        if func != "count" or len(argument.expressions) != 1:
            raise refuse("distinct_outside_count")
        return sqlkit.column(argument.expressions[0], tables), "count_distinct"
    return sqlkit.column(argument, tables), func


def _group_by_names(found: exp.Select, tables: set[str]) -> list[str]:
    group = found.args.get("group")
    if group is None:
        raise refuse("no_group_by")
    sqlkit.only_clauses(group, {"expressions"})
    return [sqlkit.column(e, tables) for e in group.expressions]


def group_match(code: str, context: Context) -> dict[str, Any]:
    found = sqlkit.parse_select(code, context)
    sqlkit.only_clauses(found, {"expressions", "from_", "group"})
    tables = sqlkit.from_input(found, context)
    keys: list[str] = []
    aggs: list[dict[str, Any]] = []
    for item in found.expressions:
        if isinstance(item, exp.Alias):
            name, func = _read_aggregate(item.this, tables)
            aggs.append(
                {"column": name, "func": func, "as": sqlkit.quoted_name(item.args["alias"])}
            )
        elif aggs:
            raise refuse("key_after_aggregate")
        else:
            keys.append(sqlkit.column(item, tables))
    if not keys or not aggs or sorted(_group_by_names(found, tables)) != sorted(keys):
        raise refuse("group_by_differs")
    return {"by": keys, "aggs": aggs}


# --- fixture.join -----------------------------------------------------------------------------

JOIN_SCHEMA: Final[dict[str, Any]] = {
    "$schema": SCHEMA,
    "type": "object",
    "properties": {
        "kind": {"enum": ["inner", "left", "right", "full"]},
        "keys": {
            "type": "array",
            "minItems": 1,
            "maxItems": 50,
            "items": {
                "type": "object",
                "properties": {"left": NAME, "right": NAME},
                "required": ["left", "right"],
                "additionalProperties": False,
            },
        },
        "bring": {"type": "array", "minItems": 1, "maxItems": 100, "items": NAME},
    },
    "required": ["kind", "keys", "bring"],
    "additionalProperties": False,
}
JOIN_KINDS: Final = {
    "inner": "INNER JOIN",
    "left": "LEFT JOIN",
    "right": "RIGHT JOIN",
    "full": "FULL JOIN",
}
JOIN_READ: Final = {
    (None, None): "inner", (None, "INNER"): "inner", ("LEFT", None): "left",
    ("LEFT", "OUTER"): "left", ("RIGHT", None): "right", ("RIGHT", "OUTER"): "right",
    ("FULL", None): "full", ("FULL", "OUTER"): "full",
}  # fmt: skip


def join_validate(params: Mapping[str, Any]) -> list[Problem]:
    found: list[Problem] = []
    pairs = [(k["left"], k["right"]) for k in params["keys"]]
    if len(set(pairs)) != len(pairs):
        found.append(Problem("/params/keys", "not_distinct"))
    if len(set(params["bring"])) != len(params["bring"]):
        found.append(Problem("/params/bring", "not_distinct"))
    return found


def join_generate(params: Mapping[str, Any], context: Context) -> str:
    left, right = (sqlkit.reference(name) for name in context.references[:2])
    bring = [f"r.{sqlkit.ident(c)}" for c in params["bring"]]
    on = " AND ".join(
        f"l.{sqlkit.ident(k['left'])} = r.{sqlkit.ident(k['right'])}" for k in params["keys"]
    )
    join = f"{JOIN_KINDS[params['kind']]} {right} AS r\n  ON {on}"
    return sqlkit.select(["l.*", *bring], f"{left} AS l", joins=[join])


def _join_key(node: exp.Expr, left: str, right: str) -> dict[str, str]:
    if not isinstance(node, exp.EQ):
        raise refuse("not_an_equality")
    sides: dict[str, str] = {}
    for operand in (node.left, node.right):
        if not isinstance(operand, exp.Column) or operand.args.get("table") is None:
            raise refuse("unqualified_key")
        sides[sqlkit.identifier_text(operand.args["table"])] = sqlkit.quoted_name(operand.this)
    if set(sides) != {left, right}:
        raise refuse("key_not_across_sides")
    return {"left": sides[left], "right": sides[right]}


def join_match(code: str, context: Context) -> dict[str, Any]:
    found = sqlkit.parse_select(code, context)
    sqlkit.only_clauses(found, {"expressions", "from_", "joins"})
    left_names = sqlkit.from_input(found, context, 0)
    joins = found.args.get("joins") or []
    if len(joins) != 1 or len(context.references) != 2:
        raise refuse("exactly_one_join")
    join = joins[0]
    right_names = sqlkit.input_table(join.this, context, 1)
    if len(left_names) != 1 or len(right_names) != 1 or left_names == right_names:
        raise refuse("aliases_required")
    (left,), (right,) = left_names, right_names
    if join.args.get("method") or join.args.get("using") or join.args.get("global_"):
        raise refuse("join_form")
    kind = JOIN_READ.get((join.args.get("side"), join.args.get("kind")))
    on = join.args.get("on")
    if kind is None or on is None:
        raise refuse("join_form")
    keys = [_join_key(k, left, right) for k in sqlkit.flatten(on, exp.And)]
    items = found.expressions
    star = items[0] if items else None
    if not (isinstance(star, exp.Column) and isinstance(star.this, exp.Star)):
        raise refuse("left_star_required")
    if star.args.get("table") is None or sqlkit.identifier_text(star.args["table"]) != left:
        raise refuse("left_star_required")
    if len(items) < 2 or any(i.args.get("table") is None for i in items[1:]):
        raise refuse("unqualified_column")
    return {"kind": kind, "keys": keys, "bring": [sqlkit.column(i, {right}) for i in items[1:]]}


# --- fixture.pivot ----------------------------------------------------------------------------

PIVOT_SCHEMA: Final[dict[str, Any]] = {
    "$schema": SCHEMA,
    "type": "object",
    "properties": {
        "index": {"type": "array", "minItems": 1, "maxItems": 50, "items": NAME},
        "column": NAME,
        "values": {
            "type": "array",
            "minItems": 1,
            "maxItems": 50,
            "items": {"type": ["integer", "string"], "maxLength": 1000},
        },
        "value_column": NAME,
        "agg": {"enum": ["sum", "avg", "min", "max", "count"]},
    },
    "required": ["index", "column", "values", "value_column", "agg"],
    "additionalProperties": False,
}


def pivot_validate(params: Mapping[str, Any]) -> list[Problem]:
    found: list[Problem] = []
    if len(set(params["index"])) != len(params["index"]):
        found.append(Problem("/params/index", "not_distinct"))
    if not all(type(v) in (int, str) for v in params["values"]):
        found.append(Problem("/params/values", "wrong_type"))
    texts = [str(v) for v in params["values"]]
    if len(set(texts)) != len(texts) or set(texts) & set(params["index"]):
        found.append(Problem("/params/values", "not_distinct"))
    return found


def pivot_generate(params: Mapping[str, Any], context: Context) -> str:
    keys = [sqlkit.ident(c) for c in params["index"]]
    func = FUNCTIONS[params["agg"]]
    cells = [
        f"{func}(CASE WHEN {sqlkit.ident(params['column'])} = {sqlkit.literal(v)} "
        f"THEN {sqlkit.ident(params['value_column'])} END) AS {sqlkit.ident(str(v))}"
        for v in params["values"]
    ]
    return sqlkit.select([*keys, *cells], sqlkit.reference(context.references[0]), group_by=keys)


def _pivot_cell(node: exp.Expr, tables: set[str]) -> tuple[str, str, int | str, str]:
    func = AGGREGATES.get(type(node))
    case = node.this if func else None
    default = case.args.get("default") if isinstance(case, exp.Case) else None
    if not isinstance(case, exp.Case) or (
        default is not None and not isinstance(default, exp.Null)
    ):
        raise refuse("not_conditional_aggregate")
    ifs = case.args.get("ifs") or []
    if func is None or len(ifs) != 1 or case.args.get("this"):
        raise refuse("not_conditional_aggregate")
    test = sqlkit.unwrap(ifs[0].this)
    if not isinstance(test, exp.EQ):
        raise refuse("not_a_comparison")
    value = sqlkit.value_of(test.right)
    if isinstance(value, float):
        raise refuse("not_a_constant")
    return func, sqlkit.column(test.left, tables), value, sqlkit.column(ifs[0].args["true"], tables)


def pivot_match(code: str, context: Context) -> dict[str, Any]:
    found = sqlkit.parse_select(code, context)
    sqlkit.only_clauses(found, {"expressions", "from_", "group"})
    tables = sqlkit.from_input(found, context)
    index: list[str] = []
    cells: list[tuple[str, str, int | str, str]] = []
    for item in found.expressions:
        if isinstance(item, exp.Alias):
            cell = _pivot_cell(item.this, tables)
            if sqlkit.quoted_name(item.args["alias"]) != str(cell[2]):
                raise refuse("alias_is_not_the_value")
            cells.append(cell)
        elif cells:
            raise refuse("key_after_aggregate")
        else:
            index.append(sqlkit.column(item, tables))
    if not index or not cells or sorted(_group_by_names(found, tables)) != sorted(index):
        raise refuse("group_by_differs")
    funcs, columns, values, value_columns = zip(*cells, strict=True)
    if len(set(funcs)) != 1 or len(set(columns)) != 1 or len(set(value_columns)) != 1:
        raise refuse("cells_differ")
    return {
        "index": index,
        "column": columns[0],
        "values": list(values),
        "value_column": value_columns[0],
        "agg": funcs[0],
    }


# --- fixture.select ---------------------------------------------------------------------------

SELECT_SCHEMA: Final[dict[str, Any]] = {
    "$schema": SCHEMA,
    "type": "object",
    "properties": {"columns": {"type": "array", "minItems": 1, "maxItems": 100, "items": NAME}},
    "required": ["columns"],
    "additionalProperties": False,
}


def select_validate(params: Mapping[str, Any]) -> list[Problem]:
    if len(set(params["columns"])) != len(params["columns"]):
        return [Problem("/params/columns", "not_distinct")]
    return []


def select_generate(params: Mapping[str, Any], context: Context) -> str:
    items = [sqlkit.ident(c) for c in params["columns"]]
    return sqlkit.select(items, sqlkit.reference(context.references[0]))


def select_match(code: str, context: Context) -> dict[str, Any]:
    found = sqlkit.parse_select(code, context)
    sqlkit.only_clauses(found, {"expressions", "from_"})
    tables = sqlkit.from_input(found, context)
    return {"columns": [sqlkit.column(item, tables) for item in found.expressions]}


def select_plan(
    params: Mapping[str, Any], inputs: Sequence[nodes.PlanNode], context: PlanContext
) -> nodes.PlanNode:
    items = tuple(
        nodes.ProjectItem(expression=nodes.Column(name=name), alias=name)
        for name in params["columns"]
    )
    return nodes.Project(input=inputs[0], items=items)


# --- The types --------------------------------------------------------------------------------


def _none(
    params: Mapping[str, Any], inputs: Sequence[nodes.PlanNode], context: PlanContext
) -> nodes.PlanNode:
    raise NotImplementedError("this fixture type has no plan builder")


def _type(
    name: str, schema: dict[str, Any], validate: Any, generate: Any, matcher: Any, plan: Any
) -> StepType:
    return StepType(
        type=name,
        version=1,
        language="sql",
        targets=("recipe",),
        category="fixture",
        params_schema=schema,
        form=(),
        requirements=("FR-CODE-001", "FR-CODE-005"),
        validate=validate,
        plan=plan,
        generators={"recipe": generate},
        matchers={"recipe": matcher},
    )


FILTER = _type(
    "fixture.filter", FILTER_SCHEMA, filter_validate, filter_generate, filter_match, filter_plan
)
GROUP = _type("fixture.group", GROUP_SCHEMA, group_validate, group_generate, group_match, _none)
JOIN = _type("fixture.join", JOIN_SCHEMA, join_validate, join_generate, join_match, _none)
PIVOT = _type("fixture.pivot", PIVOT_SCHEMA, pivot_validate, pivot_generate, pivot_match, _none)
SELECT = _type(
    "fixture.select", SELECT_SCHEMA, select_validate, select_generate, select_match, select_plan
)
SQL_TYPES: Final = (FILTER, GROUP, JOIN, PIVOT, SELECT)
