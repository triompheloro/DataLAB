# SPDX-License-Identifier: AGPL-3.0-or-later
"""How large a plan is when written out and how its columns follow from its nodes: the bounds
that keep a recipe or a statement from growing a plan without limit (WP-M2-09), and the names of
the columns a step leaves, which the next code step may refer to."""

from collections.abc import Mapping
from typing import Any

from datalab_query.planner.plan import (
    Aggregate,
    Distinct,
    Filter,
    Limit,
    Materialise,
    PlanNode,
    Project,
    Scan,
    Sort,
    Union,
    Values,
)


def plan_size(node: Any, memo: dict[int, int] | None = None) -> int:
    """The nodes of a plan as written out: a node that two parents share is counted twice, so
    a plan that doubles at every step is large long before it is built. Each shared object is
    measured once, so this is linear in what is held in memory."""
    memo = {} if memo is None else memo
    # Iterative, children before parents: a deep plan must not be a deep recursion.
    pending = [node]
    while pending:
        current = pending[-1]
        key = id(current)
        if key in memo:
            pending.pop()
            continue
        children = [
            child
            for name in ("input", "left", "right")
            if (child := getattr(current, name, None)) is not None
        ]
        children += list(getattr(current, "inputs", ()))
        waiting = [child for child in children if id(child) not in memo]
        if waiting:
            pending.extend(waiting)
            continue
        memo[key] = 1 + sum(memo[id(child)] for child in children)
        pending.pop()
    return memo[id(node)]


def columns_of(
    node: PlanNode, known: Mapping[int, tuple[str, ...] | None]
) -> tuple[str, ...] | None:
    """The columns a plan gives, in order; None when they are not known (after a Python step,
    or a join). `known` gives the columns of the plans it was built on, by identity."""
    if id(node) in known:
        return known[id(node)]
    match node:
        case Scan(columns=columns):
            return columns
        case Project(items=items):
            return tuple(item.alias for item in items)
        case Aggregate(group_by=keys, measures=measures):
            names = [key.name for key in keys if hasattr(key, "name")]
            return tuple(names) + tuple(measure.alias for measure in measures)
        case Values(columns=columns):
            return columns
        case Filter(input=inner) | Sort(input=inner) | Limit(input=inner) | Distinct(input=inner):
            return columns_of(inner, known)
        case Union(inputs=inputs):
            return columns_of(inputs[0], known)
        case Materialise():
            return None
    return None
