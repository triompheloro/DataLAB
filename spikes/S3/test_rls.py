# SPDX-License-Identifier: AGPL-3.0-or-later
# ruff: noqa: E501, S101
# Justification: E501 - prose reasons and SQL snippets stay on one line, so that a case reads as one statement; S101 - pytest checks with assert (the repository exempts only its tests/ folders), throwaway spike
"""Acceptance criterion 3: no formula of the suite can widen the rows a security rule leaves.

Every case of the suite, written without any security scenario, is run again under each
scenario of rls.py. The expected result is the oracle on the model restricted in plain Python by
the same rule; a single extra row or a changed total fails the case. A structural check
adds that the generated SQL names a raw table only inside the secured scans."""

import re
from typing import Any

import pytest
from allcases import ALL
from compiler import Security
from engine import connect
from exprparse import CompileError
from oracle import load_model
from rls import SCENARIOS
from runner import run, to_sql

# R-021 (ROUND(1.005, 2)) is a constant that fails in every scenario for a reason unrelated to which
# rows are visible (S3.md, gap G13); it is left out here so that this test checks rows only.
KNOWN_VALUE_FAILURES = {"R-021"}
PLAIN = [c for c in ALL if not c.rls and c.kind != "error" and c.id not in KNOWN_VALUE_FAILURES]
MODEL = load_model()


@pytest.fixture(scope="module")
def con():  # type: ignore[no-untyped-def]
    return connect()


@pytest.mark.req("FR-EXPR-005")
@pytest.mark.parametrize("scenario", sorted(SCENARIOS))
def test_no_formula_widens_the_secured_rows(scenario: str, con: Any) -> None:
    security, secured = SCENARIOS[scenario].security, SCENARIOS[scenario].secure(MODEL)
    failures = []
    for case in PLAIN:
        outcome = run(case, con, security, case.expected(secured))
        if outcome.status != "pass":
            failures.append(f"{case.id} ({case.expr[:50]}): {outcome.reason}")
    assert not failures, (
        f"{len(failures)} of {len(PLAIN)} cases differ under {scenario}: {failures[:5]}"
    )


@pytest.mark.req("FR-EXPR-005")
@pytest.mark.parametrize("scenario", sorted(SCENARIOS))
def test_raw_tables_are_only_read_by_the_secured_scans(scenario: str) -> None:
    security = SCENARIOS[scenario].security
    for case in ALL:
        if case.kind == "error" and not case.row:
            continue
        try:
            sql = to_sql(case, security)
        except CompileError:
            continue
        for line in sql.splitlines():
            if "raw_" in line:
                assert re.match(
                    r"^(WITH )?s_\w+ AS \(SELECT \* FROM raw_\w+ AS \"\w+\"( WHERE .*)?\)[,]?$",
                    line,
                ), (case.id, line)


@pytest.mark.req("FR-EXPR-005")
def test_the_unsecured_user_sees_everything(con: Any) -> None:
    case = next(c for c in ALL if c.id == "A-001")
    assert con.execute(to_sql(case, Security())).fetchall() == [(126_000,)]
