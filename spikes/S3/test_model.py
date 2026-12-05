# SPDX-License-Identifier: AGPL-3.0-or-later
# ruff: noqa: E501, S101
# Justification: E501 - prose reasons and SQL snippets stay on one line, so that a case reads as one statement; S101 - pytest checks with assert (the repository exempts only its tests/ folders), throwaway spike
"""The sample model: files match the generator, and the totals derived by hand hold."""

import csv
from pathlib import Path

import make_model
from oracle import load_model, total

MODEL = Path(__file__).resolve().parent / "model"


def test_files_are_the_generator_output() -> None:
    for name, rows in (
        ("Calendar", make_model.calendar_rows()),
        ("Customers", make_model.customer_rows()),
        ("Products", make_model.product_rows()),
        ("Sales", make_model.sale_rows()),
    ):
        with (MODEL / f"{name}.csv").open(encoding="utf-8", newline="") as handle:
            stored = list(csv.DictReader(handle))
        assert stored == [{k: str(v) for k, v in row.items()} for row in rows], name


def test_totals_derived_by_hand() -> None:
    model = load_model()
    assert len(model.sales) == 1200
    assert total(model.sales, "Sales.Quantity") == 3600  # 240 cycles of 1+2+3+4+5
    assert total(model.sales) == 126_000  # 40 blocks of 30 orders, 10 * 15 * 21 = 3,150 each
    assert len(model.customers) == 8 and len(model.products) == 6
    assert len(model.calendar) == 731  # 2023 (365) + 2024 (366)
    assert (
        sum(1 for r in model.sales if r["Sales.Status"] is None) == 92
    )  # multiples of 13 up to 1,200
    assert sum(1 for r in model.sales if r["Sales.DiscountPct"] is None) == 120  # multiples of 10
    assert sum(1 for r in model.sales if r["Sales.CustomerId"] is None) == 1  # the last order
    assert {r["Sales.Region"] for r in model.sales} == {"West", "East", "North", "South"}
    assert all(
        sum(1 for r in model.sales if r["Sales.Region"] == region) == 300
        for region in ("West", "East", "North", "South")
    )
