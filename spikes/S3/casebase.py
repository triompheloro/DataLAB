# SPDX-License-Identifier: AGPL-3.0-or-later
"""The shape of a reference case and the oracle's context helper."""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import schema
from oracle import Group, Model, groups


@dataclass
class Case:
    id: str
    kind: str  # measure | column | filter | error
    expr: str
    why: str
    dataset: str = "Sales"  # row cases: the dataset of the expression
    group_by: list[str] = field(default_factory=list)
    filters: list[str] = field(default_factory=list)
    vis: list[tuple[tuple[str, ...], Callable[[dict[str, Any]], bool]]] = field(
        default_factory=list
    )
    oracle: Callable[..., Any] | None = None  # measure: f(Group); column: f(row); filter: f(row)
    code: str = ""  # error cases: the error code the compiler must raise
    gap: str = ""  # specification gap id when the expectation is a choice, not a rule
    family: str = ""  # shared by cases generated from one template
    row: bool = False  # error cases: compiled as a row expression of `dataset`
    rls: str = ""  # a security scenario of rls.py applied to this very case

    def expected(self, model: Model) -> Any:
        """Expected result on `model` (already secured when the case has an `rls` scenario)."""
        if self.kind == "error":
            return {"error": self.code}
        if self.oracle is None:
            raise ValueError(f"case {self.id} has no oracle")
        if self.kind == "measure":

            def vis(row: dict[str, Any]) -> bool:
                return all(pred(row) for _, pred in self.vis)

            return [[*g.key, self.oracle(g)] for g in groups(model, self.group_by, vis, self.vis)]
        rows = model_rows(model, self.dataset)
        key = f"{self.dataset}.{schema.KEYS[self.dataset]}"
        if self.kind == "filter":
            return [r[key] for r in rows if self.oracle(r)]
        return [[r[key], self.oracle(r)] for r in rows]


def model_rows(model: Model, dataset: str) -> list[dict[str, Any]]:
    return {
        "Sales": model.sales,
        "Customers": model.customers,
        "Products": model.products,
        "Calendar": model.calendar,
    }[dataset]


def ds_cols(dataset: str) -> set[str]:
    return {f"{dataset}.{c}" for c in schema.COLUMNS[dataset]}


def ctx(
    g: Group, drop: set[str] | str = frozenset(), add: tuple = (), keep_only: set[str] | None = None
) -> list[dict[str, Any]]:  # type: ignore[type-arg]
    """The fact rows of the evaluation context a CALCULATE builds, in plain Python.

    Start from every row the user may see; apply the query's visual filters and group binding
    except those on dropped columns (`"*"` drops them all); then the added predicates.
    """
    out = []
    for r in g.all:
        if drop != "*":
            if any(not pred(r) for cols, pred in g.visuals if not (set(cols) & set(drop))):
                continue
            if any(r[c] != v for c, v in zip(g.names, g.key, strict=True) if c not in drop):
                continue
        if all(pred(r) for pred in add):
            out.append(r)
    return out


def dates0(g: Group) -> list[Any]:
    """The dates of the date table in the group's own context: its calendar keys and filters."""
    days = []
    for c in g.model.calendar:
        if any(c[n] != v for n, v in zip(g.names, g.key, strict=True) if n.startswith("Calendar.")):
            continue
        if all(pred(c) for cols, pred in g.visuals if all(x.startswith("Calendar.") for x in cols)):
            days.append(c["Calendar.Date"])
    return days


def in_dates(
    g: Group, dates: Any, drop: set[str] | str | None = None, add: tuple = ()
) -> list[dict[str, Any]]:  # type: ignore[type-arg]
    """Rows of the non-calendar context whose order date is in `dates`."""
    wanted = set(dates)
    base = ctx(g, drop=ds_cols("Calendar") | (drop if isinstance(drop, set) else set()), add=add)
    return [r for r in base if r["Sales.OrderDate"] in wanted]
