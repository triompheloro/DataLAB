# SPDX-License-Identifier: AGPL-3.0-or-later
"""Global search (WP-M1-13 part d; FR-NAV-003; #63, decision 11)."""

import time
import uuid
from typing import Any

import httpx
import pytest
from datalab_api.db import tables
from sqlalchemy import insert, text

from .conftest import ApiSite, assert_conforms
from .test_catalogue_objects import team

pytestmark = pytest.mark.anyio


async def indexed(
    site: ApiSite, workspace_id: uuid.UUID, owner: uuid.UUID, name: str, **values: Any
) -> uuid.UUID:
    """An object as the catalogue writes it, with its search vector."""
    object_id = uuid.uuid7()
    description = values.get("description", "")
    tags = values.get("tags", [])
    async with site.database.transaction() as connection:
        await connection.execute(
            insert(tables.object_).values(
                id=object_id,
                workspace_id=workspace_id,
                type="dashboard",
                name=name,
                owner_id=owner,
                search=text("to_tsvector('simple', :words)").bindparams(
                    words=" ".join([name, description, *tags])
                ),
                **values,
            )
        )
    return object_id


async def found(client: httpx.AsyncClient, q: str, **params: str) -> list[str]:
    answer = await client.get("/api/v1/search", params={"q": q, **params})
    assert answer.status_code == 200, answer.text
    return [item["name"] for item in answer.json()["items"]]


@pytest.mark.req("FR-NAV-003")
async def test_search_finds_by_name_description_and_tag_as_prefixes(api_site: ApiSite) -> None:
    workspace_id, people = await team(api_site)
    await indexed(api_site, workspace_id, people["ada"], "Quarterly revenue")
    await indexed(api_site, workspace_id, people["ada"], "Churn", description="revenue lost")
    await indexed(api_site, workspace_id, people["ada"], "Leads", tags=["marketing"])
    async with await api_site.session("carol") as carol:
        answer = await carol.get("/api/v1/search", params={"q": "reven"})
        assert_conforms(answer, "GET", "/api/v1/search")
        # The name matches better than the description.
        assert [item["name"] for item in answer.json()["items"]] == ["Quarterly revenue", "Churn"]
        assert await found(carol, "market") == ["Leads"]
        assert await found(carol, "quarterly reven") == ["Quarterly revenue"]
        assert await found(carol, "quarterly churn") == []
        assert await found(carol, "*:& !|") == []


@pytest.mark.req("FR-NAV-003")
async def test_search_never_shows_what_the_caller_may_not_view(api_site: ApiSite) -> None:
    workspace_id, people = await team(api_site)
    await indexed(api_site, workspace_id, people["ada"], "Revenue shared")
    await indexed(
        api_site, workspace_id, people["ada"], "Revenue deleted", deleted_at=api_site.clock.now()
    )
    async with await api_site.session("dan") as dan:
        assert await found(dan, "revenue") == []
    async with await api_site.session("carol") as carol:
        assert await found(carol, "revenue") == ["Revenue shared"]
        assert await found(carol, "revenue", workspace_id=str(uuid.uuid7())) == []


@pytest.mark.req("FR-NAV-003")
async def test_search_goes_page_by_page_without_a_total(api_site: ApiSite) -> None:
    workspace_id, people = await team(api_site)
    for number in range(5):
        await indexed(api_site, workspace_id, people["ada"], f"Report {number}")
    async with await api_site.session("carol") as carol:
        first = (await carol.get("/api/v1/search", params={"q": "report", "limit": "3"})).json()
        assert set(first) == {"items", "next_cursor"}
        rest = (
            await carol.get(
                "/api/v1/search",
                params={"q": "report", "limit": "3", "cursor": first["next_cursor"]},
            )
        ).json()
        assert "next_cursor" not in rest
        bad = await carol.get("/api/v1/search", params={"q": "report", "cursor": "!!"})
        assert bad.status_code == 400
    names = [item["name"] for item in first["items"] + rest["items"]]
    assert sorted(names) == [f"Report {number}" for number in range(5)]


@pytest.mark.req("FR-NAV-003")
async def test_search_answers_quickly_on_a_hundred_thousand_objects(
    api_site: ApiSite, record_property: Any
) -> None:
    """WP-M1-13's working target is 500 ms on the test machine, "not a requirement; report the
    measured value" (the sheet's notes): the value is reported, and the bound below only guards
    against a regression. Row-level security keeps the full-text index from being used (#66)."""
    workspace_id, people = await team(api_site)
    other = uuid.uuid7()
    async with api_site.database.transaction() as connection:
        await connection.execute(insert(tables.workspace).values(id=other, name="Other"))
        # Half in the caller's workspace, half in one they do not belong to.
        await connection.execute(
            text(
                "INSERT INTO object (id, workspace_id, type, name, description, owner_id, tags, "
                "search) SELECT gen_random_uuid(), CASE WHEN n % 2 = 0 THEN :mine ELSE :other END, "
                "'dashboard', 'Report ' || n, 'about sales in region ' || (n % 50), :owner, "
                "ARRAY['t' || (n % 20)], to_tsvector('simple', 'Report ' || n || ' about sales "
                "in region ' || (n % 50) || ' t' || (n % 20)) FROM generate_series(1, 100000) n"
            ).bindparams(mine=workspace_id, other=other, owner=people["ada"])
        )
        await connection.execute(text("ANALYZE object"))
    async with await api_site.session("carol") as carol:
        await carol.get("/api/v1/search", params={"q": "sales"})
        started = time.perf_counter()
        answer = await carol.get("/api/v1/search", params={"q": "region 7"})
        elapsed = time.perf_counter() - started
    assert answer.status_code == 200
    assert len(answer.json()["items"]) == 50
    record_property("search_seconds", round(elapsed, 3))
    print(f"search on 100,000 objects: {elapsed * 1000:.0f} ms")
    assert elapsed < 2.0
