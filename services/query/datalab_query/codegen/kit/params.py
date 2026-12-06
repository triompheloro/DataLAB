# SPDX-License-Identifier: AGPL-3.0-or-later
# ruff: noqa: S311
# Justification: S311 - seeded pseudo-random parameter sets for a test; nothing here is a secret
"""Seeded random parameter sets, valid for each fixture type: the "random valid parameters" of
the round-trip property. A step type's own tests write a function of the same shape,
`random.Random -> params`, and give it to the kit.

The names are awkward on purpose: spaces, quotes, accents, reserved words, a placeholder, a
backslash, comment markers."""

import random
from collections.abc import Callable
from typing import Any, Final

from datalab_query.codegen.context import Context

# The column names and texts that the parameters draw from.
NAMES: Final = [
    "Status", "Amount", "Region", "Year", "Order Date", "select", "from", "Café", 'a"b', "x'y",
    "{input}", "Weird\\name", "123", "naïve col", "ID", "Total (EUR)", "a,b", "--x", "/*y*/",
]  # fmt: skip
TEXTS: Final = [
    "paid", "o'brien", 'say "hi"', "{input}", "été", "a b", "", "N", "x--y", "100", "back\\slash",
]  # fmt: skip
FLOATS: Final = [0.5, 12.25, -0.5, 1e-05, 3.0, 100.0, 0.1, 123456.789]
ALIAS_POOL: Final = [*NAMES, "Total", "Orders", "n", "Say ok"]
Parameters = Callable[[random.Random], dict[str, Any]]

# How each fixture type is called: its inputs and output.
CONTEXTS: Final = {
    "fixture.filter": Context.of("input", output="paid_orders"),
    "fixture.group": Context.of("input", output="totals"),
    "fixture.join": Context.of("orders", "customers", output="enriched"),
    "fixture.pivot": Context.of("input", output="wide"),
    "fixture.select": Context.of("input", output="picked"),
    "fixture.impute": Context.of("df", output="df_imputed"),
    "fixture.train": Context.of("df", output="model"),
}


def rng_for(step_type: str, n: int) -> random.Random:
    return random.Random(f"WP-M2-24/{step_type}/{n}")


def _pick(rng: random.Random, pool: list[str], low: int, high: int) -> list[str]:
    return rng.sample(pool, rng.randint(low, high))


def _scalar(rng: random.Random) -> Any:
    kind = rng.choice(["int", "int", "float", "text"])
    if kind == "int":
        return rng.randint(-1000, 100000)
    return rng.choice(FLOATS) if kind == "float" else rng.choice(TEXTS)


def _leaf(rng: random.Random) -> dict[str, Any]:
    field = rng.choice(NAMES)
    op = rng.choice(["eq", "ne", "gt", "ge", "lt", "le", "in", "is_null", "not_null"])
    if op in ("is_null", "not_null"):
        return {"field": field, "op": op}
    if op == "in":
        first = _scalar(rng)
        pool = TEXTS if isinstance(first, str) else FLOATS if isinstance(first, float) else None
        rest = [rng.choice(pool) if pool else rng.randint(-5, 5) for _ in range(rng.randint(0, 3))]
        return {"field": field, "op": op, "value": [first, *rest]}
    return {"field": field, "op": op, "value": _scalar(rng)}


def _group(rng: random.Random, kind: str, depth: int) -> dict[str, Any]:
    other = "any" if kind == "all" else "all"
    children = [
        _group(rng, other, depth - 1) if depth > 0 and rng.random() < 0.4 else _leaf(rng)
        for _ in range(rng.randint(2, 4))
    ]
    return {kind: children}


def filter_params(rng: random.Random) -> dict[str, Any]:
    if rng.random() < 0.15:
        return {"condition": _leaf(rng)}
    return {"condition": _group(rng, rng.choice(["all", "any"]), 2)}


def group_params(rng: random.Random) -> dict[str, Any]:
    by = _pick(rng, NAMES, 1, 3)
    aliases = [a for a in ALIAS_POOL if a not in by]
    aggs = []
    for alias in rng.sample(aliases, rng.randint(1, 4)):
        func = rng.choice(["sum", "avg", "min", "max", "count", "count_distinct"])
        column = None if func == "count" and rng.random() < 0.5 else rng.choice(NAMES)
        aggs.append({"column": column, "func": func, "as": alias})
    return {"by": by, "aggs": aggs}


def join_params(rng: random.Random) -> dict[str, Any]:
    keys = [
        {"left": rng.choice(NAMES), "right": rng.choice(NAMES)} for _ in range(rng.randint(1, 3))
    ]
    unique = [dict(t) for t in {tuple(sorted(k.items())) for k in keys}]
    unique.sort(key=lambda k: (k["left"], k["right"]))
    rng.shuffle(unique)
    return {
        "kind": rng.choice(["inner", "left", "right", "full"]),
        "keys": unique,
        "bring": _pick(rng, NAMES, 1, 4),
    }


def pivot_params(rng: random.Random) -> dict[str, Any]:
    index = _pick(rng, NAMES, 1, 2)
    if rng.random() < 0.5:
        values: list[Any] = rng.sample(range(-50, 3000), rng.randint(1, 4))
    else:
        values = [t for t in rng.sample(TEXTS, rng.randint(1, 4)) if t and t not in index]
        values = values or ["N"]
    return {
        "index": index,
        "column": rng.choice(NAMES),
        "values": values,
        "value_column": rng.choice(NAMES),
        "agg": rng.choice(["sum", "avg", "min", "max", "count"]),
    }


def impute_params(rng: random.Random) -> dict[str, Any]:
    columns = []
    for name in _pick(rng, NAMES, 1, 5):
        strategy = rng.choice(["mean", "median", "mode", "constant"])
        spec: dict[str, Any] = {"column": name, "strategy": strategy}
        if strategy == "constant":
            spec["value"] = _scalar(rng)
        columns.append(spec)
    return {"columns": columns}


def train_params(rng: random.Random) -> dict[str, Any]:
    model = rng.choice(["linear_regression", "logistic_regression", "random_forest_classifier"])
    hyper: dict[str, Any] = {}
    if model == "logistic_regression":
        hyper = {"C": rng.choice([f for f in FLOATS if f > 0]), "max_iter": rng.randint(50, 2000)}
    elif model == "random_forest_classifier":
        hyper = {"n_estimators": rng.randint(1, 500), "max_depth": rng.randint(1, 30)}
    return {
        "model": model,
        "features": _pick(rng, NAMES, 1, 4),
        "target": rng.choice(NAMES),
        "test_size": rng.choice([0.1, 0.2, 0.25, 0.3, 0.33, 0.5]),
        "seed": rng.choice([0, 1, 7, 42, 2024, 999999]),
        "hyperparams": hyper,
    }


def select_params(rng: random.Random) -> dict[str, Any]:
    return {"columns": _pick(rng, NAMES, 1, 12)}


PARAMETERS: Final[dict[str, Parameters]] = {
    "fixture.filter": filter_params,
    "fixture.group": group_params,
    "fixture.join": join_params,
    "fixture.pivot": pivot_params,
    "fixture.select": select_params,
    "fixture.impute": impute_params,
    "fixture.train": train_params,
}


def parameter_sets(step_type: str, count: int = 100) -> list[dict[str, Any]]:
    """`count` parameter sets for a fixture type, the same every time."""
    return [PARAMETERS[step_type](rng_for(step_type, n)) for n in range(count)]


def _numeric(node: Any, rng: random.Random, key: str = "") -> Any:
    if isinstance(node, dict):
        return {k: _numeric(v, rng, k) for k, v in node.items()}
    if isinstance(node, list):
        return [_numeric(v, rng, key) for v in node]
    if key == "value" and isinstance(node, (int, float, str)) and not isinstance(node, bool):
        return rng.randint(0, 9)
    return node


def _in_lists(node: dict[str, Any], rng: random.Random) -> None:
    for kids in (node.get("all"), node.get("any")):
        for kid in kids or []:
            _in_lists(kid, rng)
    if node.get("op") == "in":
        node["value"] = [rng.randint(0, 9) for _ in node["value"]]


def runnable_sets(step_type: str, count: int = 100) -> list[dict[str, Any]]:
    """Parameter sets that run on the kit's tables: every constant an integer from 0 to 9 (a
    pivot value too), the others as they are, and, for the group, no distinct count (the plan
    vocabulary has none)."""
    found = []
    for n, params in enumerate(parameter_sets(step_type, count)):
        rng = random.Random(f"WP-M2-24/runnable/{step_type}/{n}")
        changed = _numeric(params, rng)
        if step_type == "fixture.pivot":
            changed["values"] = rng.sample(range(10), rng.randint(1, 4))
            changed["index"] = [c for c in changed["index"] if c not in map(str, changed["values"])]
            changed["index"] = changed["index"] or ["Status"]
        if step_type == "fixture.filter":
            _in_lists(changed["condition"], rng)
        if step_type == "fixture.group":
            for agg in changed["aggs"]:
                if agg["func"] == "count_distinct":
                    agg["func"] = "count"
        found.append(changed)
    return found
