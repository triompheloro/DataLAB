# SPDX-License-Identifier: AGPL-3.0-or-later
# ruff: noqa: E501
# Justification: E501 - prose reasons and SQL snippets stay on one line, so that a case reads as one statement
"""Row-level security scenarios: the rules given to the compiler, and the same restriction written
as a plain-Python filter of the model for the oracle (AC3)."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from compiler import Security
from oracle import Model


@dataclass
class Scenario:
    security: Security
    secure: Callable[[Model], Model]
    why: str


def _rules(dataset: str, *rules: tuple[str, str]) -> dict[str, list[tuple[frozenset[str], str]]]:
    return {dataset: [(frozenset({group}), text) for group, text in rules]}


SCENARIOS: dict[str, Scenario] = {
    "west_only": Scenario(
        Security(
            frozenset({"sales-west"}),
            {"region": "West"},
            "ann@example.test",
            _rules("Sales", ("sales-west", 'Sales[Region] = USERATTRIBUTE("region")')),
        ),
        lambda m: m.secured(sales_keep=lambda s: s["Sales.Region"] == "West"),
        "A rule on the fact table that reads a user attribute.",
    ),
    "fr_customers": Scenario(
        Security(
            frozenset({"fr-team"}),
            {},
            "bob@example.test",
            _rules("Customers", ("fr-team", 'Customers[Country] = "FR"')),
        ),
        lambda m: m.secured(customers_keep=lambda c: c["Customers.Country"] == "FR"),
        "A rule on a dimension: it must filter the sales through the relationship (FR-WS-043), even when no query column mentions Customers.",
    ),
    "two_rules": Scenario(
        Security(
            frozenset({"g-west", "g-east"}),
            {},
            "cy@example.test",
            _rules(
                "Sales", ("g-west", 'Sales[Region] = "West"'), ("g-east", 'Sales[Region] = "East"')
            ),
        ),
        lambda m: m.secured(sales_keep=lambda s: s["Sales.Region"] in ("West", "East")),
        "Two rules whose principals both include the user: their union.",
    ),
    "no_rule_matches": Scenario(
        Security(
            frozenset({"other"}),
            {},
            "di@example.test",
            _rules("Sales", ("sales-west", 'Sales[Region] = "West"')),
        ),
        lambda m: m.secured(sales_keep=lambda s: False),
        "The dataset has rules, none applies to the user: an empty relation.",
    ),
    "year_2024": Scenario(
        Security(
            frozenset({"y24"}),
            {},
            "ed@example.test",
            _rules("Calendar", ("y24", "Calendar[Year] = 2024")),
        ),
        lambda m: m.secured(calendar_keep=lambda c: c["Calendar.Year"] == 2024),
        "A rule on the date table: period functions must not reach back to 2023.",
    ),
    "hardware": Scenario(
        Security(
            frozenset({"hw"}),
            {},
            "flo@example.test",
            _rules("Products", ("hw", 'Products[Category] = "Hardware"')),
        ),
        lambda m: m.secured(products_keep=lambda p: p["Products.Category"] == "Hardware"),
        "A rule on the product dimension.",
    ),
    "missing_attribute": Scenario(
        Security(
            frozenset({"sx"}),
            {},
            "gus@example.test",
            _rules("Sales", ("sx", 'Sales[Status] = USERATTRIBUTE("status")')),
        ),
        lambda m: m.secured(sales_keep=lambda s: False),
        "The rule reads an attribute the user lacks: it grants nothing (deny by default), even though some orders have an empty status.",
    ),
}


def secured_model(name: str, model: Model) -> Any:
    return SCENARIOS[name].secure(model)
