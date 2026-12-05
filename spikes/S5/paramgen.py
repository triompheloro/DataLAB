# SPDX-License-Identifier: AGPL-3.0-or-later
# ruff: noqa: S311
# Justification: S311 - seeded pseudo-random parameter sets for a test; nothing here is a secret
"""Seeded random parameter sets, valid for each step type (acceptance criterion 1)."""

import random
from typing import Any

# Awkward on purpose: spaces, quotes, accents, reserved words, a placeholder, a backslash.
NAMES = [
    "Status", "Amount", "Region", "Year", "Order Date", "select", "from", "Café", 'a"b', "x'y",
    "{input}", "Weird\\name", "123", "naïve col", "ID", "Total (EUR)", "a,b", "--x", "/*y*/",
]  # fmt: skip
TEXTS = [
    "paid",
    "o'brien",
    'say "hi"',
    "{input}",
    "été",
    "a b",
    "",
    "N",
    "x--y",
    "100",
    "back\\slash",
]
FLOATS = [0.5, 12.25, -0.5, 1e-05, 3.0, 100.0, 0.1, 123456.789]
ALIAS_POOL = [*NAMES, "Total", "Orders", "n", "Say ok"]


def rng_for(step_type: str, n: int) -> random.Random:
    return random.Random(f"S5/{step_type}/{n}")


def pick(rng: random.Random, pool: list[str], low: int, high: int) -> list[str]:
    return rng.sample(pool, rng.randint(low, high))


def scalar(rng: random.Random) -> Any:
    kind = rng.choice(["int", "int", "float", "text"])
    if kind == "int":
        return rng.randint(-1000, 100000)
    return rng.choice(FLOATS) if kind == "float" else rng.choice(TEXTS)


def leaf(rng: random.Random) -> dict[str, Any]:
    field = rng.choice(NAMES)
    op = rng.choice(["eq", "ne", "gt", "ge", "lt", "le", "in", "is_null", "not_null"])
    if op in ("is_null", "not_null"):
        return {"field": field, "op": op}
    if op == "in":
        first = scalar(rng)
        pool = TEXTS if isinstance(first, str) else FLOATS if isinstance(first, float) else None
        values = [first] + [
            rng.choice(pool) if pool else rng.randint(-5, 5) for _ in range(rng.randint(0, 3))
        ]
        return {"field": field, "op": op, "value": values}
    return {"field": field, "op": op, "value": scalar(rng)}


def group(rng: random.Random, kind: str, depth: int) -> dict[str, Any]:
    other = "any" if kind == "all" else "all"
    children = [
        group(rng, other, depth - 1) if depth > 0 and rng.random() < 0.4 else leaf(rng)
        for _ in range(rng.randint(2, 4))
    ]
    return {kind: children}


def filter_params(rng: random.Random) -> dict[str, Any]:
    if rng.random() < 0.15:
        return {"condition": leaf(rng)}
    return {"condition": group(rng, rng.choice(["all", "any"]), 2)}


def group_params(rng: random.Random) -> dict[str, Any]:
    by = pick(rng, NAMES, 1, 3)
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
        "bring": pick(rng, NAMES, 1, 4),
    }


def pivot_params(rng: random.Random) -> dict[str, Any]:
    index = pick(rng, NAMES, 1, 2)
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
    for name in pick(rng, NAMES, 1, 5):
        strategy = rng.choice(["mean", "median", "mode", "constant"])
        spec: dict[str, Any] = {"column": name, "strategy": strategy}
        if strategy == "constant":
            spec["value"] = scalar(rng)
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
        "features": pick(rng, NAMES, 1, 4),
        "target": rng.choice(NAMES),
        "test_size": rng.choice([0.1, 0.2, 0.25, 0.3, 0.33, 0.5]),
        "seed": rng.choice([0, 1, 7, 42, 2024, 999999]),
        "hyperparams": hyper,
    }


PARAM_GENERATORS = {
    "rows.filter": filter_params,
    "reshape.group": group_params,
    "combine.join": join_params,
    "reshape.pivot": pivot_params,
    "ml.impute": impute_params,
    "ml.train": train_params,
}


def parameter_sets(step_type: str, count: int = 100) -> list[dict[str, Any]]:
    return [PARAM_GENERATORS[step_type](rng_for(step_type, n)) for n in range(count)]
