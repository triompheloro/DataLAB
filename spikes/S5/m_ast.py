# SPDX-License-Identifier: AGPL-3.0-or-later
"""Technique "ast": syntax-tree pattern matching (SQLGlot for SQL, `ast` for Python).

Each matcher walks the tree against the pattern of its step type and reads the parameters off it.
Anything the pattern does not name is a refusal. Nothing is regenerated or compared afterwards.
"""

import ast
from typing import Any

from common import NoMatch, only_clauses, parse_select, placeholder, refuse
from sqlglot import exp

CMP = {exp.EQ: "eq", exp.NEQ: "ne", exp.GT: "gt", exp.GTE: "ge", exp.LT: "lt", exp.LTE: "le"}
AGGS = {exp.Sum: "sum", exp.Avg: "avg", exp.Min: "min", exp.Max: "max", exp.Count: "count"}


# ---- SQL pieces -------------------------------------------------------------------------------


def quoted_name(node: exp.Expression) -> str:
    """The text of a double-quoted identifier; an unquoted one is a refusal."""
    if not isinstance(node, exp.Identifier) or not node.args.get("quoted"):
        raise refuse("unquoted identifier")
    return str(node.this)


def column(node: exp.Expression, tables: set[str]) -> str:
    """A quoted column, unqualified or qualified by one of the given table names."""
    if not isinstance(node, exp.Column) or node.args.get("db") or node.args.get("catalog"):
        raise refuse("not a column")
    qualifier = node.args.get("table")
    if qualifier is not None and quoted_or_plain(qualifier) not in tables:
        raise refuse("unknown qualifier")
    return quoted_name(node.this)


def quoted_or_plain(node: exp.Expression) -> str:
    if not isinstance(node, exp.Identifier):
        raise refuse("not an identifier")
    return str(node.this)


def number(node: exp.Literal, negative: bool) -> int | float:
    text = str(node.this)
    value: int | float = int(text) if text.isdigit() else float(text)
    return -value if negative else value


def value_of(node: exp.Expression) -> int | float | str:
    if isinstance(node, exp.Neg) and isinstance(node.this, exp.Literal):
        if node.this.is_string:
            raise refuse("negated string")
        return number(node.this, True)
    if not isinstance(node, exp.Literal):
        raise refuse("not a literal")
    return str(node.this) if node.is_string else number(node, False)


def from_table(
    select: exp.Select, context: dict[str, Any], index: int
) -> tuple[exp.Table, set[str]]:
    source = select.args.get("from_")
    table = source.this if index == 0 and source is not None else None
    if not isinstance(table, exp.Table) or table.args.get("db") or table.args.get("joins"):
        raise refuse("unexpected FROM")
    if str(table.this.this) != placeholder(context["inputs"][index]):
        raise refuse("another input")
    return table, table_names(table)


def table_names(table: exp.Table) -> set[str]:
    alias = table.args.get("alias")
    return {quoted_or_plain(alias.this)} if alias is not None else set()


# ---- rows.filter ------------------------------------------------------------------------------


def flatten(node: exp.Expression, kind: type) -> list[exp.Expression]:
    while isinstance(node, exp.Paren):
        node = node.this
    if isinstance(node, kind):
        return flatten(node.left, kind) + flatten(node.right, kind)
    return [node]


def leaf(node: exp.Expression, tables: set[str]) -> dict[str, Any]:
    if isinstance(node, exp.Not) and isinstance(node.this, exp.Is):
        node = node.this
        if not isinstance(node.expression, exp.Null):
            raise refuse("IS NOT something")
        return {"field": column(node.this, tables), "op": "not_null"}
    if isinstance(node, exp.Is):
        if not isinstance(node.expression, exp.Null):
            raise refuse("IS something")
        return {"field": column(node.this, tables), "op": "is_null"}
    if isinstance(node, exp.In):
        if node.args.get("query") or node.args.get("unnest") or not node.expressions:
            raise refuse("IN of a query")
        values = [value_of(v) for v in node.expressions]
        return {"field": column(node.this, tables), "op": "in", "value": values}
    op = CMP.get(type(node))
    if op is None:
        raise refuse("not a comparison")
    return {"field": column(node.left, tables), "op": op, "value": value_of(node.right)}


def condition(node: exp.Expression, tables: set[str]) -> dict[str, Any]:
    while isinstance(node, exp.Paren):
        node = node.this
    for kind, word in ((exp.And, "all"), (exp.Or, "any")):
        if isinstance(node, kind):
            return {word: [condition(c, tables) for c in flatten(node, kind)]}
    return leaf(node, tables)


def rows_filter(select: exp.Select, context: dict[str, Any]) -> dict[str, Any]:
    only_clauses(select, {"expressions", "from_", "where"})
    _, tables = from_table(select, context, 0)
    if len(select.expressions) != 1 or not isinstance(select.expressions[0], exp.Star):
        raise refuse("not SELECT *")
    where = select.args.get("where")
    if where is None:
        raise refuse("no WHERE")
    return {"condition": condition(where.this, tables)}


# ---- reshape.group ----------------------------------------------------------------------------


def aggregate(node: exp.Expression, tables: set[str]) -> tuple[str | None, str]:
    func = AGGS.get(type(node))
    if func is None:
        raise refuse("not an aggregate")
    argument = node.this
    if isinstance(argument, exp.Star):
        if func != "count":
            raise refuse("star in a non-count aggregate")
        return None, func
    if isinstance(argument, exp.Distinct):
        if func != "count" or len(argument.expressions) != 1:
            raise refuse("DISTINCT outside COUNT")
        return column(argument.expressions[0], tables), "count_distinct"
    return column(argument, tables), func


def group_by_names(select: exp.Select, tables: set[str]) -> list[str]:
    group = select.args.get("group")
    if group is None:
        raise refuse("no GROUP BY")
    only_clauses(group, {"expressions"})
    return [column(e, tables) for e in group.expressions]


def reshape_group(select: exp.Select, context: dict[str, Any]) -> dict[str, Any]:
    only_clauses(select, {"expressions", "from_", "group"})
    _, tables = from_table(select, context, 0)
    keys: list[str] = []
    aggs: list[dict[str, Any]] = []
    for item in select.expressions:
        if isinstance(item, exp.Alias):
            col, func = aggregate(item.this, tables)
            aggs.append({"column": col, "func": func, "as": quoted_name(item.args["alias"])})
        elif aggs:
            raise refuse("a key after an aggregate")
        else:
            keys.append(column(item, tables))
    aliases = [a["as"] for a in aggs]
    if not keys or not aggs or len(set(keys)) != len(keys):
        raise refuse("no key, no aggregate or repeated key")
    if len(set(aliases)) != len(aliases) or set(aliases) & set(keys):
        raise refuse("aliases collide")
    if sorted(group_by_names(select, tables)) != sorted(keys):
        raise refuse("GROUP BY differs from the keys")
    return {"by": keys, "aggs": aggs}


# ---- combine.join -----------------------------------------------------------------------------

JOIN_KIND = {
    (None, None): "inner",
    (None, "INNER"): "inner",
    ("LEFT", None): "left",
    ("LEFT", "OUTER"): "left",
    ("RIGHT", None): "right",
    ("RIGHT", "OUTER"): "right",
    ("FULL", None): "full",
    ("FULL", "OUTER"): "full",
}


def join_kind(join: exp.Join) -> str:
    if join.args.get("method") or join.args.get("using") or join.args.get("global_"):
        raise refuse("NATURAL, USING or GLOBAL join")
    kind = JOIN_KIND.get((join.args.get("side"), join.args.get("kind")))
    if kind is None:
        raise refuse("join kind")
    return kind


def join_key(node: exp.Expression, left: str, right: str) -> dict[str, str]:
    if not isinstance(node, exp.EQ):
        raise refuse("not an equality")
    sides = {}
    for operand in (node.left, node.right):
        if not isinstance(operand, exp.Column) or operand.args.get("table") is None:
            raise refuse("unqualified key")
        sides[quoted_or_plain(operand.args["table"])] = quoted_name(operand.this)
    if set(sides) != {left, right}:
        raise refuse("a key must compare the two sides")
    return {"left": sides[left], "right": sides[right]}


def combine_join(select: exp.Select, context: dict[str, Any]) -> dict[str, Any]:
    only_clauses(select, {"expressions", "from_", "joins"})
    _, lnames = from_table(select, context, 0)
    joins = select.args.get("joins") or []
    if len(joins) != 1 or not isinstance(joins[0].this, exp.Table):
        raise refuse("exactly one joined table")
    join, rtable = joins[0], joins[0].this
    rnames = table_names(rtable)
    if str(rtable.this.this) != placeholder(context["inputs"][1]) or rtable.args.get("db"):
        raise refuse("another right input")
    if len(lnames) != 1 or len(rnames) != 1 or lnames == rnames:
        raise refuse("two distinct aliases are required")
    (lalias,), (ralias,) = lnames, rnames
    on = join.args.get("on")
    if on is None:
        raise refuse("no ON")
    keys = [join_key(k, lalias, ralias) for k in flatten_and(on)]
    items = select.expressions
    star = items[0] if items else None
    if not isinstance(star, exp.Column) or not isinstance(star.this, exp.Star):
        raise refuse("the list must start with l.*")
    if quoted_or_plain(star.args.get("table") or exp.Null()) != lalias:
        raise refuse("l.* is not the left alias")
    bring = [column(i, {ralias}) for i in items[1:]]
    if not bring or any(i.args.get("table") is None for i in items[1:]):
        raise refuse("no right column, or unqualified")
    return {"kind": join_kind(join), "keys": keys, "bring": bring}


def flatten_and(node: exp.Expression) -> list[exp.Expression]:
    return flatten(node, exp.And)


# ---- reshape.pivot ----------------------------------------------------------------------------


def pivot_cell(node: exp.Expression, tables: set[str]) -> tuple[str, str, int | str, str]:
    func = AGGS.get(type(node))
    case = node.this if func else None
    if not isinstance(case, exp.Case) or (
        case.args.get("default") not in (None,)
        and not isinstance(case.args.get("default"), exp.Null)
    ):
        raise refuse("not SUM(CASE WHEN ... END)")
    ifs = case.args.get("ifs") or []
    if len(ifs) != 1 or case.args.get("this"):
        raise refuse("exactly one WHEN col = value")
    test = ifs[0].this
    while isinstance(test, exp.Paren):
        test = test.this
    if not isinstance(test, exp.EQ):
        raise refuse("not col = value")
    value = value_of(test.right)
    if isinstance(value, float):
        raise refuse("a float pivot value")
    return func, column(test.left, tables), value, column(ifs[0].args["true"], tables)


def reshape_pivot(select: exp.Select, context: dict[str, Any]) -> dict[str, Any]:
    only_clauses(select, {"expressions", "from_", "group"})
    _, tables = from_table(select, context, 0)
    index: list[str] = []
    cells: list[tuple[str, str, int | str, str]] = []
    for item in select.expressions:
        if isinstance(item, exp.Alias):
            func, col, value, val_col = pivot_cell(item.this, tables)
            if quoted_name(item.args["alias"]) != str(value):
                raise refuse("alias is not the value")
            cells.append((func or "", col, value, val_col))
        elif cells:
            raise refuse("an index column after a pivot column")
        else:
            index.append(column(item, tables))
    if not index or not cells or len(set(index)) != len(index):
        raise refuse("no index or no pivot column")
    funcs, cols, values, val_cols = zip(*cells, strict=True)
    if len(set(funcs)) != 1 or len(set(cols)) != 1 or len(set(val_cols)) != 1:
        raise refuse("pivot columns differ")
    if len({(type(v), v) for v in values}) != len(values) or len({str(v) for v in values}) != len(
        values
    ):
        raise refuse("repeated value")
    if sorted(group_by_names(select, tables)) != sorted(index):
        raise refuse("GROUP BY differs from the index")
    return {
        "index": index,
        "column": cols[0],
        "values": list(values),
        "value_column": val_cols[0],
        "agg": funcs[0],
    }


# ---- Python -----------------------------------------------------------------------------------


def parse_module(code: str) -> list[ast.stmt]:
    try:
        return ast.parse(code).body
    except (SyntaxError, ValueError) as error:
        raise refuse(f"syntax: {error}") from error


def name_is(node: ast.AST, name: str) -> bool:
    return isinstance(node, ast.Name) and node.id == name


def const_str(node: ast.AST) -> str:
    if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
        raise refuse("not a string")
    return node.value


def const_number(node: ast.AST) -> int | float | str:
    negative = isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub)
    inner = node.operand if isinstance(node, ast.UnaryOp) else node
    if not negative and isinstance(node, ast.UnaryOp):
        raise refuse("unary operator")
    if not isinstance(inner, ast.Constant) or type(inner.value) not in (int, float, str):
        raise refuse("not a constant")
    if negative and isinstance(inner.value, str):
        raise refuse("negated string")
    return -inner.value if negative else inner.value


def subscript_column(node: ast.AST, frame: str) -> str:
    if not isinstance(node, ast.Subscript) or not name_is(node.value, frame):
        raise refuse("not frame[column]")
    return const_str(node.slice)


def method_call(node: ast.AST, attr: str) -> ast.expr:
    """The receiver of a call `receiver.attr()` with no argument."""
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
        raise refuse("not a method call")
    if node.func.attr != attr or node.args or node.keywords:
        raise refuse("another method or arguments")
    return node.func.value


def fill_spec(node: ast.AST, out: str, col: str) -> dict[str, Any]:
    if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant):
        if node.slice.value != 0:
            raise refuse("not [0]")
        receiver = method_call(node.value, "mode")
        strategy = "mode"
    elif (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr
        in (
            "mean",
            "median",
        )
    ):
        receiver, strategy = method_call(node, node.func.attr), node.func.attr
    else:
        return {"column": col, "strategy": "constant", "value": const_number(node)}
    if subscript_column(receiver, out) != col:
        raise refuse("the statistic is of another column")
    return {"column": col, "strategy": strategy}


def impute_statement(stmt: ast.stmt, out: str) -> dict[str, Any]:
    if not (isinstance(stmt, ast.Assign) and len(stmt.targets) == 1):
        raise refuse("not an assignment")
    col = subscript_column(stmt.targets[0], out)
    call = stmt.value
    if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)):
        raise refuse("not a call")
    if call.func.attr != "fillna" or len(call.args) != 1 or call.keywords:
        raise refuse("not fillna(x)")
    if subscript_column(call.func.value, out) != col:
        raise refuse("fills another column")
    return fill_spec(call.args[0], out, col)


def ml_impute(body: list[ast.stmt], context: dict[str, Any]) -> dict[str, Any]:
    out, source = context["output"], context["input"]
    head = body[0] if body else None
    if not (
        isinstance(head, ast.Assign) and len(head.targets) == 1 and name_is(head.targets[0], out)
    ):
        raise refuse("no copy")
    if not name_is(method_call(head.value, "copy"), source):
        raise refuse("copy of another input")
    columns = [impute_statement(s, out) for s in body[1:]]
    names = [c["column"] for c in columns]
    if not columns or len(set(names)) != len(names):
        raise refuse("no column or a column twice")
    return {"columns": columns}


MODEL_CLASSES = {
    ("sklearn.linear_model", "LinearRegression"): ("linear_regression", ()),
    ("sklearn.linear_model", "LogisticRegression"): ("logistic_regression", ("C", "max_iter")),
    ("sklearn.ensemble", "RandomForestClassifier"): (
        "random_forest_classifier",
        ("n_estimators", "max_depth"),
    ),
}
HYPER_TYPES = {"C": float, "max_iter": int, "n_estimators": int, "max_depth": int}


def keyword_values(call: ast.Call, allowed: tuple[str, ...], positional: int = 0) -> dict[str, Any]:
    if len(call.args) != positional or any(k.arg is None for k in call.keywords):
        raise refuse("positional or ** arguments")
    names = [k.arg for k in call.keywords]
    if sorted(n or "" for n in names) != sorted(allowed) or len(set(names)) != len(names):
        raise refuse("arguments differ")
    values = {}
    for keyword in call.keywords:
        values[keyword.arg] = const_number(keyword.value)
    return values


def typed(value: Any, kind: type) -> Any:
    if type(value) is not kind:
        raise refuse("wrong type")
    return value


def import_pairs(stmts: list[ast.stmt]) -> set[tuple[str, str]]:
    pairs = set()
    for stmt in stmts:
        if not isinstance(stmt, ast.ImportFrom) or stmt.level or len(stmt.names) != 1:
            raise refuse("not a plain from-import")
        alias = stmt.names[0]
        if alias.asname is not None or stmt.module is None:
            raise refuse("an import alias")
        pairs.add((stmt.module, alias.name))
    return pairs


def assign_target(stmt: ast.stmt, name: str) -> ast.expr:
    if not (
        isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and name_is(stmt.targets[0], name)
    ):
        raise refuse(f"expected {name} = ...")
    return stmt.value


def train_features(stmts: list[ast.stmt], frame: str) -> tuple[list[str], str]:
    x = assign_target(stmts[0], "X")
    if not (
        isinstance(x, ast.Subscript) and name_is(x.value, frame) and isinstance(x.slice, ast.List)
    ):
        raise refuse("X is not df[[...]]")
    features = [const_str(e) for e in x.slice.elts]
    if not features or len(set(features)) != len(features):
        raise refuse("no feature or a repeated one")
    return features, subscript_column(assign_target(stmts[1], "y"), frame)


def train_split(stmt: ast.stmt) -> tuple[float, int]:
    target = stmt.targets[0] if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 else None
    names = ["X_train", "X_test", "y_train", "y_test"]
    if not (
        isinstance(target, ast.Tuple) and [getattr(e, "id", None) for e in target.elts] == names
    ):
        raise refuse("not the four-way split")
    call = stmt.value
    if not (isinstance(call, ast.Call) and name_is(call.func, "train_test_split")):
        raise refuse("not train_test_split")
    if len(call.args) != 2 or not (name_is(call.args[0], "X") and name_is(call.args[1], "y")):
        raise refuse("split of something else")
    values = keyword_values(call, ("test_size", "random_state"), positional=2)
    size = typed(values["test_size"], float)
    if not 0 < size < 1:
        raise refuse("test size out of range")
    return size, typed(values["random_state"], int)


def ml_train(body: list[ast.stmt], context: dict[str, Any]) -> dict[str, Any]:
    if len(body) != 7:
        raise refuse("not seven statements")
    pairs = import_pairs(body[:2])
    split_import = ("sklearn.model_selection", "train_test_split")
    models = [p for p in pairs if p != split_import]
    if split_import not in pairs or len(models) != 1 or models[0] not in MODEL_CLASSES:
        raise refuse("imports")
    model_name, hyper_names = MODEL_CLASSES[models[0]]
    features, target = train_features(body[2:4], context["input"])
    test_size, seed = train_split(body[4])
    call = assign_target(body[5], "model")
    if not (isinstance(call, ast.Call) and name_is(call.func, models[0][1])):
        raise refuse("the model is not the imported class")
    seeded = model_name != "linear_regression"
    values = keyword_values(call, (*hyper_names, *(("random_state",) if seeded else ())))
    if seeded and typed(values.pop("random_state"), int) != seed:
        raise refuse("another seed in the model")
    hyper = {k: typed(v, HYPER_TYPES[k]) for k, v in values.items()}
    fit = body[6]
    expected_fit = ast.parse("model.fit(X_train, y_train)").body[0]
    if ast.dump(fit) != ast.dump(expected_fit):
        raise refuse("not model.fit(X_train, y_train)")
    return {
        "model": model_name,
        "features": features,
        "target": target,
        "test_size": test_size,
        "seed": seed,
        "hyperparams": hyper,
    }


SQL_MATCHERS = {
    "rows.filter": rows_filter,
    "reshape.group": reshape_group,
    "combine.join": combine_join,
    "reshape.pivot": reshape_pivot,
}
PY_MATCHERS = {"ml.impute": ml_impute, "ml.train": ml_train}


def match(step_type: str, code: str, context: dict[str, Any]) -> dict[str, Any]:
    """The parameters of the step, or NoMatch."""
    if step_type in SQL_MATCHERS:
        return SQL_MATCHERS[step_type](parse_select(code, context), context)
    return PY_MATCHERS[step_type](parse_module(code), context)


__all__ = ["NoMatch", "match"]
