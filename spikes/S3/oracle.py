# SPDX-License-Identifier: AGPL-3.0-or-later
"""The independent oracle: the sample model as plain Python rows, and the helpers the reference
suite uses to compute expected values *without* the compiler, SQL or DuckDB.

Rows are dicts keyed `Dataset.Column`; a sale carries its related columns (`Customers.Country`,
`Calendar.Year`, ...), `None` for an empty value.
"""

import csv
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import schema

MODEL = Path(__file__).resolve().parent / "model"


def _convert(kind: str, text: str) -> Any:
    if text == "":
        return None
    if kind == "int":
        return int(text)
    if kind == "num":
        return float(text)
    if kind == "date":
        return date.fromisoformat(text)
    return text


def load_csv(dataset: str) -> list[dict[str, Any]]:
    with (MODEL / f"{dataset}.csv").open(encoding="utf-8", newline="") as handle:
        return [
            {f"{dataset}.{c}": _convert(schema.COLUMNS[dataset][c], v) for c, v in row.items()}
            for row in csv.DictReader(handle)
        ]


@dataclass
class Model:
    sales: list[dict[str, Any]]
    customers: list[dict[str, Any]]
    products: list[dict[str, Any]]
    calendar: list[dict[str, Any]]

    def secured(self, customers_keep=None, sales_keep=None, products_keep=None, calendar_keep=None):  # type: ignore[no-untyped-def]
        """The model after row-level security rules, as the oracle's own plain-Python filter.

        A fact row survives only if its customer survives (rules propagate along relationships).
        """
        customers = [c for c in self.customers if customers_keep is None or customers_keep(c)]
        products = [p for p in self.products if products_keep is None or products_keep(p)]
        calendar = [c for c in self.calendar if calendar_keep is None or calendar_keep(c)]
        ids = {
            "Customers": {c["Customers.Id"] for c in customers},
            "Products": {p["Products.Id"] for p in products},
        }
        dates = {c["Calendar.Date"] for c in calendar}
        sales = []
        for s in self.sales:
            if sales_keep is not None and not sales_keep(s):
                continue
            if customers_keep is not None and s["Sales.CustomerId"] not in ids["Customers"]:
                continue
            if products_keep is not None and s["Sales.ProductId"] not in ids["Products"]:
                continue
            if calendar_keep is not None and s["Sales.OrderDate"] not in dates:
                continue
            sales.append(s)
        return Model(sales, customers, products, calendar)


def load_model() -> Model:
    customers = {c["Customers.Id"]: c for c in load_csv("Customers")}
    products = {p["Products.Id"]: p for p in load_csv("Products")}
    calendar = {c["Calendar.Date"]: c for c in load_csv("Calendar")}
    sales = []
    for s in load_csv("Sales"):
        row = dict(s)
        for table, key in (
            (customers, "Sales.CustomerId"),
            (products, "Sales.ProductId"),
            (calendar, "Sales.OrderDate"),
        ):
            related = table.get(s[key])
            columns = next(iter(table.values())).keys()
            for column in columns:
                row[column] = related[column] if related else None
        sales.append(row)
    return Model(sales, list(customers.values()), list(products.values()), list(calendar.values()))


# ---------------------------------------------------------------------- group contexts
@dataclass
class Group:
    """One group of a query for the oracle: its key, its rows, and the other row sets."""

    key: tuple  # type: ignore[type-arg]
    rows: list[dict[str, Any]]  # rows of the group under the visual filters
    vis: list[dict[str, Any]]  # every row under the visual filters
    all: list[dict[str, Any]]  # every row the user may see (after security)
    model: Model
    names: tuple = ()  # type: ignore[type-arg]  # the group-by columns
    visuals: tuple = ()  # type: ignore[type-arg]  # the visual filters: (columns, predicate)


def groups(model: Model, group_by: list[str], vis=None, visuals=()) -> list[Group]:  # type: ignore[no-untyped-def]
    visible = [r for r in model.sales if vis is None or vis(r)]
    if not group_by:  # a query without grouping always has its one total row, even over no rows
        return [Group((), visible, visible, model.sales, model, (), tuple(visuals))]
    keys = sorted(
        {tuple(r[g] for g in group_by) for r in visible},
        key=lambda k: tuple((v is None, v) for v in k),
    )
    return [
        Group(
            k,
            [r for r in visible if tuple(r[g] for g in group_by) == k],
            visible,
            model.sales,
            model,
            tuple(group_by),
            tuple(visuals),
        )
        for k in keys
    ]


def total(rows: list[dict[str, Any]], column: str = "Sales.Amount") -> Any:
    values = [r[column] for r in rows if r[column] is not None]
    return sum(values) if values else None


def rev(rows: list[dict[str, Any]], pred=None) -> Any:  # type: ignore[no-untyped-def]
    return total([r for r in rows if pred is None or pred(r)])


def div(a: Any, b: Any, otherwise: Any = None) -> Any:
    a, b = a or 0, b or 0
    return otherwise if b == 0 else a / b


def add_months(d: date, months: int) -> date:
    index = d.year * 12 + d.month - 1 + months
    year, month = divmod(index, 12)
    month += 1
    last = [
        31,
        29 if year % 4 == 0 and (year % 100 or year % 400 == 0) else 28,
        31,
        30,
        31,
        30,
        31,
        31,
        30,
        31,
        30,
        31,
    ][month - 1]
    return date(year, month, min(d.day, last))


def month_index(d: date) -> int:
    return d.year * 12 + d.month - 1


def days_of(model: Model, pred) -> list[date]:  # type: ignore[no-untyped-def]
    """Calendar dates satisfying a hand-written predicate on a calendar row."""
    return [c["Calendar.Date"] for c in model.calendar if pred(c)]


def sales_on(rows: list[dict[str, Any]], dates) -> list[dict[str, Any]]:  # type: ignore[no-untyped-def]
    wanted = set(dates)
    return [r for r in rows if r["Sales.OrderDate"] in wanted]


def day_range(first: date, last: date) -> list[date]:
    return [first + timedelta(days=n) for n in range((last - first).days + 1)]
