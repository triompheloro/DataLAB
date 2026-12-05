# SPDX-License-Identifier: AGPL-3.0-or-later
# ruff: noqa: S101
# Justification: S101 - assertions are how pytest tests check results (the folder is not tests/)
"""The corpus labels are independent of the matchers; for SQL they are also checked against an
engine: an edit labelled match or either runs and returns what its expected parameters return."""

import json
from pathlib import Path

import fixture
import pytest
from gen import generate

CORPUS = Path(__file__).parent / "corpus"
SQL_TYPES = ["rows.filter", "reshape.group", "combine.join", "reshape.pivot"]


def cases(step_type: str) -> list[dict]:
    return [json.loads(line) for line in (CORPUS / f"{step_type}.jsonl").read_text().splitlines()]


@pytest.fixture(scope="module")
def con():
    return fixture.build_connection()


@pytest.mark.req("FR-CODE-005")
@pytest.mark.parametrize("step_type", SQL_TYPES)
def test_labelled_match_means_same_rows(step_type, con):
    wrong = []
    for case in cases(step_type):
        if case["expected"] == "reject":
            continue
        expected = fixture.rows_of(con, generate(step_type, case["params"], case["context"]))
        try:
            actual = fixture.rows_of(con, case["code"])
        except Exception as error:
            wrong.append((case["id"], f"does not run: {error}"[:90]))
            continue
        if actual != expected:
            wrong.append((case["id"], "other rows"))
    assert wrong == []
