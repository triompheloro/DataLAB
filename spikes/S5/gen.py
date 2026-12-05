# SPDX-License-Identifier: AGPL-3.0-or-later
"""Generators of spike S5: parameters to code, one per step type (deterministic, no state)."""

import json
from typing import Any

SQL_OPS = {"eq": "=", "ne": "<>", "gt": ">", "ge": ">=", "lt": "<", "le": "<="}
SQL_FUNCS = {"sum": "SUM", "avg": "AVG", "min": "MIN", "max": "MAX", "count": "COUNT"}
JOIN_KINDS = {
    "inner": "INNER JOIN",
    "left": "LEFT JOIN",
    "right": "RIGHT JOIN",
    "full": "FULL JOIN",
}


def ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def literal(value: Any) -> str:
    if isinstance(value, str):
        return "'" + value.replace("'", "''") + "'"
    return repr(value)


def condition(node: dict[str, Any], top: bool = True) -> str:
    for word, joiner in (("all", " AND "), ("any", " OR ")):
        if word in node:
            text = joiner.join(condition(child, top=False) for child in node[word])
            return text if top else f"({text})"
    name, op = ident(node["field"]), node["op"]
    if op == "is_null":
        return f"{name} IS NULL"
    if op == "not_null":
        return f"{name} IS NOT NULL"
    if op == "in":
        return f"{name} IN ({', '.join(literal(v) for v in node['value'])})"
    return f"{name} {SQL_OPS[op]} {literal(node['value'])}"


def rows_filter(params: dict[str, Any], context: dict[str, Any]) -> str:
    return f"SELECT *\nFROM {{input}}\nWHERE {condition(params['condition'])}"


def aggregate(agg: dict[str, Any]) -> str:
    func = agg["func"]
    if func == "count_distinct":
        return f"COUNT(DISTINCT {ident(agg['column'])})"
    argument = "*" if agg["column"] is None else ident(agg["column"])
    return f"{SQL_FUNCS[func]}({argument})"


def reshape_group(params: dict[str, Any], context: dict[str, Any]) -> str:
    keys = [ident(c) for c in params["by"]]
    aggs = [f"{aggregate(a)} AS {ident(a['as'])}" for a in params["aggs"]]
    return f"SELECT {', '.join(keys + aggs)}\nFROM {{input}}\nGROUP BY {', '.join(keys)}"


def combine_join(params: dict[str, Any], context: dict[str, Any]) -> str:
    left, right = context["inputs"]
    bring = "".join(f", r.{ident(c)}" for c in params["bring"])
    on = " AND ".join(f"l.{ident(k['left'])} = r.{ident(k['right'])}" for k in params["keys"])
    return (
        f"SELECT l.*{bring}\nFROM {{{left}}} AS l\n"
        f"{JOIN_KINDS[params['kind']]} {{{right}}} AS r\n  ON {on}"
    )


def reshape_pivot(params: dict[str, Any], context: dict[str, Any]) -> str:
    keys = [ident(c) for c in params["index"]]
    func = SQL_FUNCS[params["agg"]]
    cases = [
        f"  {func}(CASE WHEN {ident(params['column'])} = {literal(v)} "
        f"THEN {ident(params['value_column'])} END) AS {ident(str(v))}"
        for v in params["values"]
    ]
    return (
        f"SELECT {', '.join(keys)},\n"
        + ",\n".join(cases)
        + f"\nFROM {{input}}\nGROUP BY {', '.join(keys)}"
    )


def py_str(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def py_value(value: Any) -> str:
    return py_str(value) if isinstance(value, str) else repr(value)


def ml_impute(params: dict[str, Any], context: dict[str, Any]) -> str:
    out = context["output"]
    lines = [f"{out} = {context['input']}.copy()"]
    for spec in params["columns"]:
        col = f"{out}[{py_str(spec['column'])}]"
        strategy = spec["strategy"]
        if strategy == "constant":
            fill = py_value(spec["value"])
        elif strategy == "mode":
            fill = f"{col}.mode()[0]"
        else:
            fill = f"{col}.{strategy}()"
        lines.append(f"{col} = {col}.fillna({fill})")
    return "\n".join(lines)


MODELS = {
    "linear_regression": ("sklearn.linear_model", "LinearRegression", (), False),
    "logistic_regression": ("sklearn.linear_model", "LogisticRegression", ("C", "max_iter"), True),
    "random_forest_classifier": (
        "sklearn.ensemble",
        "RandomForestClassifier",
        ("n_estimators", "max_depth"),
        True,
    ),
}


def ml_train(params: dict[str, Any], context: dict[str, Any]) -> str:
    module, cls, names, seeded = MODELS[params["model"]]
    frame = context["input"]
    args = [f"{n}={params['hyperparams'][n]!r}" for n in names]
    if seeded:
        args.append(f"random_state={params['seed']!r}")
    features = ", ".join(py_str(c) for c in params["features"])
    return (
        f"from {module} import {cls}\n"
        "from sklearn.model_selection import train_test_split\n\n"
        f"X = {frame}[[{features}]]\n"
        f"y = {frame}[{py_str(params['target'])}]\n"
        "X_train, X_test, y_train, y_test = train_test_split("
        f"X, y, test_size={params['test_size']!r}, random_state={params['seed']!r})\n"
        f"model = {cls}({', '.join(args)})\n"
        "model.fit(X_train, y_train)"
    )


GENERATORS = {
    "rows.filter": rows_filter,
    "reshape.group": reshape_group,
    "combine.join": combine_join,
    "reshape.pivot": reshape_pivot,
    "ml.impute": ml_impute,
    "ml.train": ml_train,
}
CONTEXTS: dict[str, dict[str, Any]] = {
    "rows.filter": {"inputs": ["input"], "output": "paid_orders"},
    "reshape.group": {"inputs": ["input"], "output": "totals"},
    "combine.join": {"inputs": ["orders", "customers"], "output": "enriched"},
    "reshape.pivot": {"inputs": ["input"], "output": "wide"},
    "ml.impute": {"input": "df", "output": "df_imputed"},
    "ml.train": {"input": "df", "output": "model"},
}


def generate(step_type: str, params: dict[str, Any], context: dict[str, Any] | None = None) -> str:
    return GENERATORS[step_type](params, CONTEXTS[step_type] if context is None else context)
