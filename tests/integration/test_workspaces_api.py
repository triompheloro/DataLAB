# SPDX-License-Identifier: AGPL-3.0-or-later
"""Workspaces through the API (WP-M1-12 part 1; resources.md, "Workspaces"; #57)."""

import uuid
from datetime import UTC, datetime

import pytest
from datalab_api.db import tables
from sqlalchemy import insert, select

from .conftest import ApiSite, assert_conforms

pytestmark = pytest.mark.anyio
ONE: str = "/api/v1/workspaces/{workspace_id}"


async def allow_everyone(site: ApiSite) -> None:
    async with site.database.transaction() as connection:
        await connection.execute(
            insert(tables.platform_setting).values(
                name="workspace_creation", value="everyone", updated_at=datetime.now(UTC)
            )
        )


@pytest.mark.req("FR-WS-022")
async def test_a_platform_administrator_creates_a_workspace_and_administers_it(
    api_site: ApiSite,
) -> None:
    admin_id = await api_site.person("ada", platform_admin=True)
    async with await api_site.session("ada") as ada:
        created = await ada.post("/api/v1/workspaces", json={"name": " Sales ", "description": "Q"})
        assert created.status_code == 201, created.text
        assert_conforms(created, "POST", "/api/v1/workspaces")
        body = created.json()
        assert body["name"] == "Sales"
        assert body["description"] == "Q"
        assert body["my_role"] == "administrator"
        assert body["is_personal"] is False
        assert "default_theme" not in body  # absent values are omitted
        assert created.headers["Location"] == f"/api/v1/workspaces/{body['id']}"
        assert created.headers["ETag"] == body["etag"] == 'W/"1"'
        fetched = await ada.get(f"/api/v1/workspaces/{body['id']}")
        assert fetched.status_code == 200
        assert_conforms(fetched, "GET", ONE)
        assert fetched.headers["ETag"] == 'W/"1"'
        assert fetched.json() == body
    async with api_site.database.transaction() as connection:
        event = (
            await connection.execute(
                select(tables.audit_event).where(tables.audit_event.c.event == "workspace.created")
            )
        ).one()
        role = (
            await connection.execute(
                select(tables.workspace_member.c.role).where(
                    tables.workspace_member.c.workspace_id == uuid.UUID(body["id"])
                )
            )
        ).scalar_one()
    assert role == "administrator"
    assert event.actor_id == admin_id
    assert event.workspace_id == uuid.UUID(body["id"])
    assert event.details == {"is_personal": False}


@pytest.mark.req("FR-WS-022")
async def test_by_default_only_platform_administrators_create_workspaces(
    api_site: ApiSite,
) -> None:
    await api_site.person("bob")
    async with await api_site.session("bob") as bob:
        refused = await bob.post("/api/v1/workspaces", json={"name": "Mine"})
        assert refused.status_code == 403
        assert refused.json()["code"] == "permission_denied"
        await allow_everyone(api_site)
        assert (await bob.post("/api/v1/workspaces", json={"name": "Mine"})).status_code == 201
    async with api_site.database.transaction() as connection:
        refusals = (
            await connection.execute(
                select(tables.workspace.c.id).where(tables.workspace.c.name == "Mine")
            )
        ).all()
    assert len(refusals) == 1


@pytest.mark.req("FR-WS-022")
async def test_a_token_bound_to_a_workspace_creates_none_and_sees_only_its_own(
    api_site: ApiSite,
) -> None:
    await api_site.person("ada", platform_admin=True)
    async with await api_site.session("ada") as ada:
        first = (await ada.post("/api/v1/workspaces", json={"name": "A"})).json()["id"]
        second = (await ada.post("/api/v1/workspaces", json={"name": "B"})).json()["id"]
    async with await api_site.token("ada", ["read", "write", "admin"], uuid.UUID(first)) as bound:
        listed = (await bound.get("/api/v1/workspaces")).json()["items"]
        assert [item["id"] for item in listed] == [first]
        assert (await bound.get(f"/api/v1/workspaces/{second}")).status_code == 404
        assert (await bound.post("/api/v1/workspaces", json={"name": "C"})).status_code == 403


@pytest.mark.req("FR-WS-024")
async def test_a_personal_workspace_is_its_users_only(api_site: ApiSite) -> None:
    await api_site.person("ada", platform_admin=True)
    await api_site.person("bob")
    async with await api_site.session("bob") as bob:
        mine = (await bob.get("/api/v1/workspaces")).json()["items"]
        assert [(item["name"], item["is_personal"]) for item in mine] == [("bob (personal)", True)]
    async with await api_site.session("ada") as ada:
        listed = (await ada.get("/api/v1/workspaces")).json()["items"]
        assert [item["name"] for item in listed] == ["ada (personal)"]
        assert (await ada.get(f"/api/v1/workspaces/{mine[0]['id']}")).status_code == 404


@pytest.mark.req("FR-WS-023")
async def test_the_list_comes_by_pages_in_order_of_creation(api_site: ApiSite) -> None:
    await api_site.person("ada", platform_admin=True)
    async with await api_site.session("ada") as ada:
        made = [
            (await ada.post("/api/v1/workspaces", json={"name": f"W{n}"})).json()["id"]
            for n in range(3)
        ]
        first = await ada.get("/api/v1/workspaces", params={"limit": 2})
        assert_conforms(first, "GET", "/api/v1/workspaces")
        page = first.json()
        second = (
            await ada.get("/api/v1/workspaces", params={"limit": 2, "cursor": page["next_cursor"]})
        ).json()
    ids = [item["id"] for item in page["items"] + second["items"]]
    assert ids[1:] == made  # the personal workspace was made first
    assert "next_cursor" not in second


@pytest.mark.parametrize(
    "params",
    [{"cursor": "not-a-cursor!"}, {"limit": 0}, {"limit": 501}, {"cursor": "x" * 65}],
)
async def test_a_bad_page_request_is_malformed(
    api_site: ApiSite, params: dict[str, str | int]
) -> None:
    await api_site.person("ada")
    async with await api_site.session("ada") as ada:
        answer = await ada.get("/api/v1/workspaces", params=params)
    assert answer.status_code == 400
    assert answer.headers["content-type"].startswith("application/problem+json")


@pytest.mark.parametrize(
    "body",
    [{"name": ""}, {"name": "   "}, {"name": "x" * 201}, {"name": "A", "owner": "me"}, {}],
)
async def test_an_invalid_workspace_is_refused(api_site: ApiSite, body: dict[str, object]) -> None:
    await api_site.person("ada", platform_admin=True)
    async with await api_site.session("ada") as ada:
        answer = await ada.post("/api/v1/workspaces", json=body)
    assert answer.status_code == 400


async def test_a_user_deactivated_after_signing_in_is_not_authenticated(
    api_site: ApiSite,
) -> None:
    await api_site.person("ada")
    async with await api_site.session("ada") as ada:
        async with api_site.database.transaction() as connection:
            await connection.execute(
                tables.user.update()
                .where(tables.user.c.id == api_site.users["ada"])
                .values(status="deactivated")
            )
        assert (await ada.get("/api/v1/workspaces")).status_code == 401
