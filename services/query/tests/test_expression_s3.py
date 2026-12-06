# SPDX-License-Identifier: AGPL-3.0-or-later
"""The cases of the reference suite of spike S3 that belong to the logical, math, conversion, text
and date groups, over the sample model, with the results the suite expects (WP-M2-06 and -07; the
data and the cases are in `fixtures/s3/`, from commit 99bdf78 of the repository). Row expressions
give one value per row; filters give the keys of the rows they keep; the rejections never reach the
generator."""

import csv
import datetime
import json
import math
from pathlib import Path
from typing import Any

import datalab_core
import pytest
from datalab_query.sqlgen.expressions import UserFacts

from .exprkit import Columns, evaluate, schema_of

FIXTURES = Path(__file__).parent / "fixtures" / "s3"
TYPES = {
    "Sales": {
        "OrderId": "integer",
        "OrderDate": "date",
        "CustomerId": "integer",
        "ProductId": "integer",
        "Region": "text",
        "Status": "text",
        "Quantity": "integer",
        "UnitPrice": "integer",
        "Amount": "integer",
        "DiscountPct": "integer",
    },
    "Customers": {"Id": "integer", "Name": "text", "Country": "text", "Segment": "text"},
    "Products": {
        "Id": "integer",
        "Name": "text",
        "Category": "text",
        "ListPrice": "integer",
        "UnitCost": "integer",
    },
    "Calendar": {
        "Date": "date",
        "Year": "integer",
        "Quarter": "integer",
        "Month": "integer",
        "MonthName": "text",
        "YearMonth": "text",
        "Day": "integer",
    },
}
KEYS = {"Sales": "OrderId", "Customers": "Id", "Products": "Id", "Calendar": "Date"}
CASES: list[dict[str, Any]] = json.loads((FIXTURES / "cases.json").read_text("utf-8"))["cases"]


def load(dataset: str) -> Columns:
    kinds = TYPES[dataset]
    with (FIXTURES / f"{dataset}.csv").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))

    def read(kind: str, text: str) -> Any:
        if text == "":
            return None
        if kind == "integer":
            return int(text)
        if kind == "date":
            return datetime.date.fromisoformat(text)
        return text

    return {name: (kind, [read(kind, row[name]) for row in rows]) for name, kind in kinds.items()}


def agree(got: Any, wanted: Any) -> bool:
    if isinstance(got, datetime.date):
        got = got.isoformat()
    if isinstance(wanted, float) or isinstance(got, float):
        return (
            got is not None
            and wanted is not None
            and math.isclose(got, wanted, rel_tol=1e-9, abs_tol=1e-9)
        )
    return bool(got == wanted)


def runnable(case: dict[str, Any]) -> bool:
    return not case["id"].startswith("E-")


@pytest.mark.req("FR-EXPR-004", "FR-EXPR-006")
@pytest.mark.parametrize("case", [c for c in CASES if runnable(c)], ids=lambda c: c["id"])
def test_the_s3_reference_cases_of_these_groups_give_the_expected_results(
    tmp_path: Path, case: dict[str, Any]
) -> None:
    columns = load(case["dataset"])
    # F-010 reads the groups of a user who is in none.
    outcome = evaluate(tmp_path, case["expression"], columns, user=UserFacts())
    keys = columns[KEYS[case["dataset"]]][1]
    if case["kind"] == "filter":
        kept = [key for key, value in zip(keys, outcome.values, strict=True) if value is True]
        assert kept == case["expected"], case["reasoning"]
        return
    expected = case["expected"]
    if case.get("superseded"):
        # IFERROR does not replace an empty value of the data (decision #200).
        expected = [
            [key, value] for key, value in zip(keys, columns["DiscountPct"][1], strict=True)
        ]
    assert len(outcome.values) == len(expected)
    for (key, want), got in zip(expected, outcome.values, strict=True):
        assert agree(got, want), f"{case['id']} key {key}: got {got!r}, expected {want!r}"


@pytest.mark.req("FR-EXPR-009", "FR-EXPR-006")
@pytest.mark.parametrize("case", [c for c in CASES if not runnable(c)], ids=lambda c: c["id"])
def test_the_s3_rejections_never_reach_the_generator(case: dict[str, Any]) -> None:
    columns = load(case["dataset"])
    result = json.loads(
        datalab_core.compile_expression(
            case["expression"], schema_of(columns, case["dataset"]), case["dataset"]
        )
    )
    assert result["ok"] is False
    assert "plan" not in result
    assert result["diagnostics"]
