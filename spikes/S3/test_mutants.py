# SPDX-License-Identifier: AGPL-3.0-or-later
# ruff: noqa: E501, S101, S608
# Justification: E501 - prose reasons and SQL snippets stay on one line, so that a case reads as one statement; S101 - pytest checks with assert; S608 - a deliberately broken scan is built from the fixed schema names (the repository exempts only its tests/ folders), throwaway spike
"""The suite must be able to fail. Each test breaks the compiler on purpose, the way a real defect
would, and asserts that the reference cases and the security check notice (acceptance criterion 3
and the strength of the suite). Also pins the DuckDB behaviours the compiler works around."""

from typing import Any

import compiler
import pytest
from allcases import ALL
from engine import connect
from oracle import load_model
from rls import SCENARIOS
from runner import run

BY_ID = {c.id: c for c in ALL}
MODEL = load_model()


def failing(ids: list[str], monkeypatch: pytest.MonkeyPatch) -> list[str]:
    con = connect()
    bad = []
    for cid in ids:
        case = BY_ID[cid]
        scenario = SCENARIOS[case.rls]
        outcome = run(case, con, scenario.security, case.expected(scenario.secure(MODEL)))
        if outcome.status != "pass":
            bad.append(cid)
    return bad


@pytest.mark.req("FR-EXPR-005")
def test_a_scan_that_ignores_its_rule_is_caught(monkeypatch: pytest.MonkeyPatch) -> None:
    original = compiler.Compiler.secured_scans

    def no_rules(self: Any) -> str:
        return ",\n".join(
            f's_{ds} AS (SELECT * FROM raw_{ds} AS "{ds}")' for ds in compiler.schema.COLUMNS
        )

    monkeypatch.setattr(compiler.Compiler, "secured_scans", no_rules)
    assert {"S-001", "S-002", "S-006", "S-012", "S-015"} <= set(
        failing(["S-001", "S-002", "S-006", "S-012", "S-015"], monkeypatch)
    )
    monkeypatch.setattr(compiler.Compiler, "secured_scans", original)


@pytest.mark.req("FR-EXPR-005")
def test_a_left_join_to_a_secured_dimension_leaks_fact_rows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def left_joins(self: Any, used: set[str]) -> str:
        text = ""
        for ds, (fcol, dcol) in compiler.schema.RELATIONSHIPS.items():
            text += f' LEFT JOIN s_{ds} AS "{ds}" ON "Sales"."{fcol}" = "{ds}"."{dcol}"'
        return text

    monkeypatch.setattr(compiler.Compiler, "dim_joins", left_joins)
    # S-015 sums a cost, which is 0 on the leaked rows: it cannot see this defect, the counts do
    assert set(failing(["S-006", "S-007", "S-010", "S-015"], monkeypatch)) == {
        "S-006",
        "S-007",
        "S-010",
    }


@pytest.mark.req("FR-EXPR-005")
def test_an_all_that_also_clears_security_would_be_caught(monkeypatch: pytest.MonkeyPatch) -> None:
    original = compiler.Compiler.build

    def build(
        self: Any, group_by: list[str], filters: list[str], measures: list[tuple[str, str]]
    ) -> str:
        sql = original(self, group_by, filters, measures)
        return sql.replace(
            'FROM raw_Sales AS "Sales" WHERE', 'FROM raw_Sales AS "Sales" WHERE TRUE OR'
        )

    monkeypatch.setattr(compiler.Compiler, "build", build)
    assert "S-001" in failing(["S-001"], monkeypatch)


@pytest.mark.req("FR-EXPR-006")
def test_duckdb_behaviours_the_compiler_works_around() -> None:
    con = connect()
    assert con.execute("SELECT 1 / 0").fetchone() == (
        float("inf"),
    )  # an engine without errors: no empty
    assert con.execute(
        "SELECT date_sub('month', DATE '2023-01-31', DATE '2023-02-28')"
    ).fetchone() == (1,)  # Excel: 0
    with pytest.raises(Exception, match=r"out of range|Out of Range|Conversion|Invalid"):
        con.execute("SELECT make_date(2024, 14, 1)").fetchall()  # Excel rolls over to 2025-02
    assert con.execute("SELECT -7 % 3").fetchone() == (-1,)  # Excel's MOD gives 2
    assert con.execute("SELECT trim('  a   b ')").fetchone() == (
        "a   b",
    )  # Excel's TRIM gives 'a b'
