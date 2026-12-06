# SPDX-License-Identifier: AGPL-3.0-or-later
"""Generating code from the parameters of a step and matching edited code back
(`POST /api/v1/steps/generate`, `POST /api/v1/steps/match`; steps.md, "Generation and matching";
WP-M2-24; FR-CODE-001 to -003, -005, -006): the answers, the refusals with the field named, the
bounds, and that nothing is written: the two operations are read-only."""

from pathlib import Path
from typing import Any

import httpx
import pytest
from datalab_api.db import tables
from datalab_query.codegen.kit import fixture_registry
from datalab_query.planner.steptypes import StepRegistry, load
from sqlalchemy import func, select

from .conftest import ORIGIN, ApiSite, assert_conforms

pytestmark = pytest.mark.anyio
GENERATE = "/api/v1/steps/generate"
MATCH = "/api/v1/steps/match"
PAID = {"condition": {"field": "Status", "op": "eq", "value": "paid"}}
CONTEXT = {
    "inputs": [
        {
            "name": "input",
            "columns": [{"name": "Status", "type": "text"}, {"name": "Amount", "type": "number"}],
        }
    ],
    "output": "paid_orders",
}


def with_code_steps() -> StepRegistry:
    """The fixture types and the code steps of the repository: a type that writes no code."""
    found = load(Path(__file__).resolve().parents[2] / "steps")
    found.types.update(fixture_registry().types)
    return found


def generate_body(**changes: Any) -> dict[str, Any]:
    found: dict[str, Any] = {
        "type": "fixture.filter",
        "type_version": 1,
        "params": PAID,
        "language": "sql",
        "context": CONTEXT,
    }
    return {**found, **changes}


def match_body(code: str, **changes: Any) -> dict[str, Any]:
    found: dict[str, Any] = {
        "type": "fixture.filter",
        "language": "sql",
        "code": code,
        "context": CONTEXT,
    }
    return {**found, **changes}


@pytest.fixture
async def ada(api_site: ApiSite) -> Any:
    app: Any = api_site.transport.app
    app.state.step_types = with_code_steps()
    await api_site.person("ada")
    async with await api_site.session("ada") as client:
        yield client


async def audit_count(api_site: ApiSite) -> int:
    async with api_site.database.transaction() as connection:
        return int(
            (
                await connection.execute(select(func.count()).select_from(tables.audit_event))
            ).scalar_one()
        )


# --- Generate ---------------------------------------------------------------------------------


@pytest.mark.req("FR-CODE-001")
@pytest.mark.req("FR-CODE-003")
async def test_generate_answers_the_code_of_the_specification(ada: httpx.AsyncClient) -> None:
    answer = await ada.post(GENERATE, json=generate_body())
    assert answer.status_code == 200
    assert_conforms(answer, "POST", GENERATE)
    assert answer.json() == {"code": "SELECT *\nFROM {input}\nWHERE \"Status\" = 'paid'"}


@pytest.mark.req("FR-CODE-002")
async def test_generate_is_deterministic(ada: httpx.AsyncClient) -> None:
    first = await ada.post(GENERATE, json=generate_body())
    second = await ada.post(
        GENERATE, json=generate_body(context={**CONTEXT, "inputs": [{"name": "input"}]})
    )
    assert first.content == second.content


@pytest.mark.req("FR-CODE-004")
async def test_generate_writes_python_for_a_type_that_targets_it(ada: httpx.AsyncClient) -> None:
    params = {"columns": [{"column": "Age", "strategy": "mean"}]}
    context = {"inputs": [{"name": "df"}], "output": "df_imputed"}
    answer = await ada.post(
        GENERATE,
        json=generate_body(
            type="fixture.impute", params=params, language="python", context=context
        ),
    )
    assert answer.status_code == 200
    assert answer.json()["code"].startswith("df_imputed = df.copy()\n")


@pytest.mark.req("FR-CODE-001")
async def test_generate_refuses_parameters_naming_the_field_in_both_languages(
    ada: httpx.AsyncClient,
) -> None:
    body = generate_body(
        type="fixture.group",
        params={"by": ["a", "a"], "aggs": [{"column": "b", "func": "sum", "as": "n"}]},
    )
    found: dict[str, dict[str, Any]] = {}
    for language in ("en", "fr"):
        refused = await ada.post(GENERATE, json=body, headers={"Accept-Language": language})
        assert refused.status_code == 422
        found[language] = refused.json()["errors"][0]
    assert found["en"]["path"] == found["fr"]["path"] == "/params/by"
    assert found["en"]["code"] == "not_distinct"
    assert found["en"]["message"] and found["fr"]["message"] != found["en"]["message"]


@pytest.mark.req("FR-CODE-001")
@pytest.mark.parametrize(
    ("changes", "path", "code"),
    [
        ({"type": "no.such_type"}, "/type", "unknown_step_type"),
        ({"type": "code.sql", "params": {}}, "/language", "not_allowed"),
        ({"type_version": 7}, "/type_version", "unsupported_version"),
        ({"language": "python"}, "/language", "not_allowed"),
        (
            {"params": {"condition": {"field": "a", "op": "bad", "value": 1}}},
            "/params/condition",
            "invalid_value",
        ),
        ({"params": {}}, "/params/condition", "missing"),
    ],
)
async def test_generate_names_the_field_that_is_wrong(
    ada: httpx.AsyncClient, changes: dict[str, Any], path: str, code: str
) -> None:
    refused = await ada.post(GENERATE, json=generate_body(**changes))
    assert refused.status_code == 422
    assert (refused.json()["errors"][0]["path"], refused.json()["errors"][0]["code"]) == (
        path,
        code,
    )


@pytest.mark.req("NFR-SEC-008")
@pytest.mark.parametrize(
    ("changes", "path"),
    [
        ({"type": "x" * 101}, "/body/type"),
        ({"context": {"inputs": [], "output": None}}, "/body/context/inputs"),
        (
            {"context": {"inputs": [{"name": "bad name"}], "output": None}},
            "/body/context/inputs/0/name",
        ),
        ({"context": {"inputs": [{"name": "input"}] * 65, "output": None}}, "/body/context/inputs"),
        ({"language": "cobol"}, "/body/language"),
        ({"unexpected": 1}, "/body/unexpected"),
    ],
)
async def test_the_request_is_bounded_and_unknown_fields_are_refused(
    ada: httpx.AsyncClient, changes: dict[str, Any], path: str
) -> None:
    refused = await ada.post(GENERATE, json=generate_body(**changes))
    assert refused.status_code == 400
    assert refused.json()["errors"][0]["path"] == path


# --- Match ------------------------------------------------------------------------------------


@pytest.mark.req("FR-CODE-005")
async def test_match_returns_the_parameters_of_code_that_still_matches(
    ada: httpx.AsyncClient,
) -> None:
    code = "select * from {input} -- paid ones\nwhere ( \"Status\" = 'open' )"
    answer = await ada.post(MATCH, json=match_body(code))
    assert answer.status_code == 200
    assert_conforms(answer, "POST", MATCH)
    assert answer.json() == {
        "match": True,
        "params": {"condition": {"field": "Status", "op": "eq", "value": "open"}},
    }


@pytest.mark.req("FR-CODE-005")
async def test_match_of_the_generated_code_gives_back_the_parameters(
    ada: httpx.AsyncClient,
) -> None:
    code = (await ada.post(GENERATE, json=generate_body())).json()["code"]
    assert (await ada.post(MATCH, json=match_body(code))).json() == {"match": True, "params": PAID}


@pytest.mark.req("FR-CODE-006")
async def test_match_says_why_not_and_names_the_closest_type(ada: httpx.AsyncClient) -> None:
    answer = await ada.post(MATCH, json=match_body('SELECT "a", "b"\nFROM {input}'))
    assert answer.status_code == 200
    assert_conforms(answer, "POST", MATCH)
    assert answer.json() == {
        "match": False,
        "reason": "not_select_star",
        "closest_type": "fixture.select",
    }
    other = await ada.post(
        MATCH, json=match_body('SELECT * FROM {input} WHERE "a" BETWEEN 1 AND 2')
    )
    assert other.json() == {"match": False, "reason": "not_a_comparison", "closest_type": None}


@pytest.mark.req("FR-CODE-006")
async def test_match_refuses_what_the_engines_parser_refuses(ada: httpx.AsyncClient) -> None:
    code = 'SELECT *\nFROM {input}\nWHERE "A" IN (2, , 6)'
    answer = await ada.post(MATCH, json=match_body(code))
    assert answer.json()["match"] is False
    assert answer.json()["reason"] == "engine_rejected_syntax"


@pytest.mark.req("FR-CODE-006")
async def test_match_never_runs_the_code(ada: httpx.AsyncClient, api_site: ApiSite) -> None:
    for code in (
        "SELECT * FROM read_csv('/etc/passwd')",
        "COPY (SELECT 1) TO '/tmp/should-not-exist.csv'",
        "SELECT * FROM {input} WHERE a = 1; DROP TABLE x",
    ):
        answer = await ada.post(MATCH, json=match_body(code))
        assert answer.status_code == 200 and answer.json()["match"] is False
    assert not Path("/tmp/should-not-exist.csv").exists()  # noqa: S108 - the point of the test


@pytest.mark.req("NFR-SEC-008")
async def test_match_refuses_code_that_is_too_long_naming_the_field(ada: httpx.AsyncClient) -> None:
    refused = await ada.post(MATCH, json=match_body("SELECT 1".ljust(100_001)))
    assert refused.status_code == 400
    assert refused.json()["errors"][0]["path"] == "/body/code"
    unknown = await ada.post(MATCH, json=match_body("SELECT 1", type="no.such_type"))
    assert unknown.status_code == 422 and unknown.json()["errors"][0]["path"] == "/type"


# --- Access and audit -------------------------------------------------------------------------


@pytest.mark.req("FR-WS-030")
async def test_both_operations_need_a_session_or_a_read_token(api_site: ApiSite) -> None:
    app: Any = api_site.transport.app
    app.state.step_types = with_code_steps()
    await api_site.person("ada")
    async with httpx.AsyncClient(transport=api_site.transport, base_url=ORIGIN) as anonymous:
        assert (await anonymous.post(GENERATE, json=generate_body())).status_code == 401
        assert (await anonymous.post(MATCH, json=match_body("SELECT 1"))).status_code == 401
    async with await api_site.token("ada", ["read"]) as reader:
        assert (await reader.post(GENERATE, json=generate_body())).status_code == 200
        assert (await reader.post(MATCH, json=match_body("SELECT 1"))).status_code == 200


@pytest.mark.req("FR-WS-051")
async def test_the_read_only_operations_write_no_audit_event(
    ada: httpx.AsyncClient, api_site: ApiSite
) -> None:
    before = await audit_count(api_site)
    await ada.post(GENERATE, json=generate_body())
    await ada.post(MATCH, json=match_body('SELECT * FROM {input} WHERE "a" = 1'))
    await ada.post(GENERATE, json=generate_body(type="no.such_type"))
    assert await audit_count(api_site) == before
