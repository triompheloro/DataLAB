# SPDX-License-Identifier: AGPL-3.0-or-later
# ruff: noqa: E501, S101
# Justification: E501 - prose reasons and SQL snippets stay on one line, so that a case reads as one statement; S101 - pytest checks with assert (the repository exempts only its tests/ folders), throwaway spike
"""The reference suite (FR-EXPR-005, FR-EXPR-006): 200 expressions compiled to SQL, run by DuckDB, and
compared with the expected results of reference.jsonl (computed by the oracle, never the compiler)."""

import json
from pathlib import Path
from typing import Any

import build_reference
import pytest
from casebase import Case
from compiler import Security
from engine import connect
from rls import SCENARIOS
from runner import run

CASES: list[dict[str, Any]] = [
    json.loads(line)
    for line in (Path(__file__).resolve().parent / "reference.jsonl")
    .read_text(encoding="utf-8")
    .splitlines()
]


@pytest.fixture(scope="module")
def con():  # type: ignore[no-untyped-def]
    return connect()


def as_case(raw: dict[str, Any]) -> Case:
    return Case(
        raw["id"], raw["kind"], raw["expression"], raw["reasoning"], dataset=raw["dataset"], group_by=raw["group_by"],
        filters=raw["filters"], code=raw["expected"].get("error", "") if raw["kind"] == "error" else "",
        gap=",".join(raw["specification_gaps"]), rls=raw["rls"], row=raw["row_context"],
    )  # fmt: skip


@pytest.mark.req("FR-EXPR-005")
def test_the_suite_holds_200_documented_cases() -> None:
    ids = [c["id"] for c in CASES]
    assert len(ids) == 200 == len(set(ids))
    for raw in CASES:
        assert (
            raw["expression"].strip() and raw["reasoning"].strip() and raw["expected"] is not None
        ), raw["id"]
    kinds = {c["kind"] for c in CASES}
    assert kinds == {"measure", "column", "filter", "error"}


@pytest.mark.req("FR-EXPR-005")
def test_reference_file_is_the_oracle_output() -> None:
    assert build_reference.PATH.read_text(encoding="utf-8") == build_reference.text()


@pytest.mark.req("FR-EXPR-005")
@pytest.mark.req("FR-EXPR-006")
@pytest.mark.parametrize("raw", CASES, ids=[c["id"] for c in CASES])
def test_case(raw: dict[str, Any], con: Any) -> None:
    case = as_case(raw)
    security = SCENARIOS[case.rls].security if case.rls else Security()
    outcome = run(case, con, security, raw["expected"])
    assert outcome.status == "pass", f"{case.id} {case.expr}: {outcome.reason}"


@pytest.mark.req("FR-EXPR-005")
def test_every_case_with_an_empty_context_result_is_audited_for_the_empty_sum_gap() -> None:
    """A measure whose expected value is empty because a context is empty depends on G2."""
    not_g2 = {
        "M-012",
        "P-007",
        "P-008",
    }  # empty by a division by zero, which the specification settles
    for raw in CASES:
        if raw["kind"] != "measure" or raw["id"] in not_g2:
            continue
        width = len(raw["group_by"])
        if any(row[width] is None for row in raw["expected"]):
            assert "G2" in raw["specification_gaps"], raw["id"]
