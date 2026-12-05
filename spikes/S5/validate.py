# SPDX-License-Identifier: AGPL-3.0-or-later
"""The parameter schemas of the six step types, as checks (stand-in for params_schema plus the
invariants a JSON Schema cannot express). A parameter set is valid or it is not a step."""

from typing import Any

SCALAR = (int, float, str)


def is_int(value: Any) -> bool:
    return type(value) is int


def is_name(value: Any) -> bool:
    return isinstance(value, str)


def names(value: Any, minimum: int = 1) -> bool:
    return isinstance(value, list) and len(value) >= minimum and all(map(is_name, value))


def scalar(value: Any) -> bool:
    return type(value) in SCALAR


def valid_condition(node: Any, parent: str | None = None) -> bool:
    if not isinstance(node, dict):
        return False
    for word in ("all", "any"):
        if set(node) == {word}:
            kids = node[word]
            ok = isinstance(kids, list) and len(kids) >= 2 and word != parent
            return ok and all(valid_condition(k, word) for k in kids)
    op = node.get("op")
    if not is_name(node.get("field")):
        return False
    if op in ("is_null", "not_null"):
        return set(node) == {"field", "op"}
    if set(node) != {"field", "op", "value"}:
        return False
    if op == "in":
        return (
            isinstance(node["value"], list)
            and bool(node["value"])
            and all(map(scalar, node["value"]))
        )
    return op in ("eq", "ne", "gt", "ge", "lt", "le") and scalar(node["value"])


def valid_filter(p: dict[str, Any]) -> bool:
    return set(p) == {"condition"} and valid_condition(p["condition"])


def valid_group(p: dict[str, Any]) -> bool:
    if set(p) != {"by", "aggs"} or not names(p["by"]) or len(set(p["by"])) != len(p["by"]):
        return False
    aggs = p["aggs"]
    if not isinstance(aggs, list) or not aggs:
        return False
    aliases = [a.get("as") for a in aggs]
    if (
        not all(map(is_name, aliases))
        or len(set(aliases)) != len(aliases)
        or set(aliases) & set(p["by"])
    ):
        return False
    return all(valid_agg(a) for a in aggs)


def valid_agg(a: dict[str, Any]) -> bool:
    if set(a) != {"column", "func", "as"}:
        return False
    if a["func"] == "count":
        return a["column"] is None or is_name(a["column"])
    return a["func"] in ("sum", "avg", "min", "max", "count_distinct") and is_name(a["column"])


def valid_join(p: dict[str, Any]) -> bool:
    if set(p) != {"kind", "keys", "bring"} or p["kind"] not in ("inner", "left", "right", "full"):
        return False
    keys = p["keys"]
    if not isinstance(keys, list) or not keys:
        return False
    pairs = [(k.get("left"), k.get("right")) for k in keys if set(k) == {"left", "right"}]
    return (
        len(pairs) == len(keys)
        and all(map(is_name, [x for pair in pairs for x in pair]))
        and len(set(pairs)) == len(pairs)
        and names(p["bring"])
        and len(set(p["bring"])) == len(p["bring"])
    )


def valid_pivot(p: dict[str, Any]) -> bool:
    keys = {"index", "column", "values", "value_column", "agg"}
    if set(p) != keys or not names(p["index"]) or len(set(p["index"])) != len(p["index"]):
        return False
    values = p["values"]
    if not isinstance(values, list) or not values or not all(type(v) in (int, str) for v in values):
        return False
    texts = [str(v) for v in values]
    if len(set(texts)) != len(texts) or set(texts) & set(p["index"]):
        return False
    return (
        is_name(p["column"])
        and is_name(p["value_column"])
        and p["agg"] in ("sum", "avg", "min", "max", "count")
    )


def valid_impute(p: dict[str, Any]) -> bool:
    cols = p.get("columns")
    if set(p) != {"columns"} or not isinstance(cols, list) or not cols:
        return False
    if len({c.get("column") for c in cols}) != len(cols):
        return False
    return all(valid_fill(c) for c in cols)


def valid_fill(c: dict[str, Any]) -> bool:
    if not is_name(c.get("column")):
        return False
    if c.get("strategy") == "constant":
        return set(c) == {"column", "strategy", "value"} and scalar(c["value"])
    return set(c) == {"column", "strategy"} and c.get("strategy") in ("mean", "median", "mode")


HYPER = {
    "linear_regression": {},
    "logistic_regression": {"C": float, "max_iter": int},
    "random_forest_classifier": {"n_estimators": int, "max_depth": int},
}


def valid_train(p: dict[str, Any]) -> bool:
    keys = {"model", "features", "target", "test_size", "seed", "hyperparams"}
    if set(p) != keys or p["model"] not in HYPER or not names(p["features"]):
        return False
    if len(set(p["features"])) != len(p["features"]) or not is_name(p["target"]):
        return False
    size = p["test_size"]
    if type(size) is not float or not 0 < size < 1 or not is_int(p["seed"]):
        return False
    hyper, spec = p["hyperparams"], HYPER[p["model"]]
    if set(hyper) != set(spec) or not all(type(hyper[k]) is t for k, t in spec.items()):
        return False
    return all(hyper[k] > 0 for k in spec)  # C, max_iter, n_estimators and max_depth are positive


VALIDATORS = {
    "rows.filter": valid_filter,
    "reshape.group": valid_group,
    "combine.join": valid_join,
    "reshape.pivot": valid_pivot,
    "ml.impute": valid_impute,
    "ml.train": valid_train,
}


def is_valid(step_type: str, params: dict[str, Any]) -> bool:
    try:
        return VALIDATORS[step_type](params)
    except AttributeError, TypeError, KeyError:
        return False
