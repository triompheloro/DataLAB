# SPDX-License-Identifier: AGPL-3.0-or-later
"""Platform settings, the list of workspaces and the profile's creation flag (WP-M1-32;
FR-WS-022; #126)."""

import asyncio
from typing import Any

import pytest
from datalab_api.admin import settings
from datalab_api.db import tables
from sqlalchemy import select

from .conftest import ApiSite, assert_conforms

pytestmark = pytest.mark.anyio
SETTINGS = "/api/v1/admin/settings"
WORKSPACES = "/api/v1/admin/workspaces"


async def events(site: ApiSite, name: str = "settings.changed") -> list[Any]:
    async with site.database.transaction() as connection:
        query = select(tables.audit_event).where(tables.audit_event.c.event == name)
        return list((await connection.execute(query.order_by(tables.audit_event.c.seq))).all())


@pytest.mark.req("FR-WS-022")
async def test_only_a_platform_administrator_with_the_admin_scope_reads_or_changes_them(
    api_site: ApiSite,
) -> None:
    await api_site.person("root", platform_admin=True)
    await api_site.person("bob")
    async with await api_site.session("bob") as bob:
        assert (await bob.get(SETTINGS)).status_code == 403
        refused = await bob.patch(SETTINGS, json={"workspace_creation": "everyone"})
        assert refused.status_code == 403
        assert (await bob.get(WORKSPACES)).status_code == 403
    async with await api_site.token("root", ["read", "write"]) as script:
        assert (await script.get(SETTINGS)).status_code == 403
        assert (await script.get(WORKSPACES)).status_code == 403
        assert (
            await script.patch(SETTINGS, json={"workspace_creation": "everyone"})
        ).status_code == 403
    async with await api_site.token("root", ["admin"]) as script:
        assert (await script.get(SETTINGS)).status_code == 200
    [event] = await events(api_site)
    assert event.outcome == "denied"
    async with await api_site.session("root") as root:
        assert (await root.get(SETTINGS)).json()["workspace_creation"] == "platform_admins"


@pytest.mark.req("FR-WS-022")
async def test_a_change_applies_to_the_next_creation_and_profile_and_is_audited(
    api_site: ApiSite,
) -> None:
    await api_site.person("root", platform_admin=True)
    await api_site.person("bob")
    async with await api_site.session("bob") as bob:
        assert (await bob.get("/api/v1/me")).json()["may_create_workspaces"] is False
        assert (await bob.post("/api/v1/workspaces", json={"name": "X"})).status_code == 403
        async with await api_site.session("root") as root:
            first = await root.get(SETTINGS)
            assert_conforms(first, "GET", SETTINGS)
            assert first.json() == {
                "workspace_creation": "platform_admins",
                "etag": first.headers["ETag"],
            }
            changed = await root.patch(
                SETTINGS,
                json={"workspace_creation": "everyone"},
                headers={"If-Match": first.headers["ETag"]},
            )
            assert_conforms(changed, "PATCH", SETTINGS)
            assert changed.json()["workspace_creation"] == "everyone"
            assert changed.headers["ETag"] != first.headers["ETag"]
            assert (await root.get("/api/v1/me")).json()["may_create_workspaces"] is True
        assert (await bob.get("/api/v1/me")).json()["may_create_workspaces"] is True
        assert (await bob.post("/api/v1/workspaces", json={"name": "X"})).status_code == 201
    [event] = await events(api_site)
    assert (event.outcome, event.details) == ("success", {"setting": "workspace_creation"})


@pytest.mark.req("FR-WS-022")
async def test_null_returns_to_the_default_and_a_stale_version_is_refused(
    api_site: ApiSite,
) -> None:
    await api_site.person("root", platform_admin=True)
    async with await api_site.session("root") as root:
        first = await root.get(SETTINGS)
        changed = await root.patch(SETTINGS, json={"workspace_creation": "everyone"})
        stale = await root.patch(
            SETTINGS,
            json={"workspace_creation": "platform_admins"},
            headers={"If-Match": first.headers["ETag"]},
        )
        assert stale.status_code == 412
        assert stale.headers["ETag"] == changed.headers["ETag"]
        cleared = await root.patch(SETTINGS, json={"workspace_creation": None})
        assert cleared.json()["workspace_creation"] == "platform_admins"
        unchanged = await root.patch(SETTINGS, json={})
        assert unchanged.json()["workspace_creation"] == "platform_admins"
    assert len(await events(api_site)) == 2


@pytest.mark.req("FR-WS-022")
@pytest.mark.parametrize(
    "body", [{"workspace_creation": "nobody"}, {"workspace_creation": 1}, {"job_hours": "x"}]
)
async def test_an_invalid_value_is_refused_with_a_field_error_and_nothing_changes(
    api_site: ApiSite, body: dict[str, Any]
) -> None:
    await api_site.person("root", platform_admin=True)
    async with await api_site.session("root") as root:
        before = await root.get(SETTINGS)
        answer = await root.patch(SETTINGS, json=body)
        assert answer.status_code == 400
        assert [entry["path"] for entry in answer.json()["errors"]] == [f"/body/{next(iter(body))}"]
        after = await root.get(SETTINGS)
        assert after.json() == before.json()
    assert await events(api_site) == []


@pytest.mark.req("FR-WS-022")
async def test_a_token_bound_to_a_workspace_may_not_create_one(api_site: ApiSite) -> None:
    await api_site.person("root", platform_admin=True)
    async with await api_site.session("root") as root:
        created = await root.post("/api/v1/workspaces", json={"name": "Team"})
    async with await api_site.token("root", ["read", "write"], created.json()["id"]) as bound:
        assert (await bound.get("/api/v1/me")).json()["may_create_workspaces"] is False
        assert (await bound.post("/api/v1/workspaces", json={"name": "Y"})).status_code == 403


@pytest.mark.req("FR-WS-022")
async def test_the_list_of_workspaces_gives_administrators_and_counts_never_content(
    api_site: ApiSite,
) -> None:
    root_id = await api_site.person("root", platform_admin=True)
    bob_id = await api_site.person("bob")
    async with await api_site.session("root") as root:
        team = (await root.post("/api/v1/workspaces", json={"name": "Team"})).json()["id"]
        await root.put(
            f"/api/v1/workspaces/{team}/members/{bob_id}",
            json={"principal_type": "user", "role": "viewer"},
        )
        await root.post("/api/v1/folders", json={"workspace_id": team, "name": "Secret plans"})
        listed = await root.get(WORKSPACES)
        assert_conforms(listed, "GET", WORKSPACES)
        found = {item["name"]: item for item in listed.json()["items"]}
        assert found["Team"] == {
            "id": team,
            "name": "Team",
            "is_personal": False,
            "administrators": [
                {"principal_id": str(root_id), "principal_type": "user", "name": "root"}
            ],
            "member_count": 2,
        }
        assert found["bob (personal)"]["is_personal"] is True
        assert found["bob (personal)"]["administrators"][0]["principal_id"] == str(bob_id)
        assert "Secret plans" not in listed.text
        paged = await root.get(WORKSPACES, params={"limit": 1})
        assert len(paged.json()["items"]) == 1
        rest = await root.get(
            WORKSPACES, params={"limit": 10, "cursor": paged.json()["next_cursor"]}
        )
        ids = [paged.json()["items"][0]["id"]] + [item["id"] for item in rest.json()["items"]]
        assert sorted(ids) == sorted(item["id"] for item in listed.json()["items"])


@pytest.mark.req("FR-WS-022")
async def test_a_first_change_holds_the_version_so_a_second_one_waits(api_site: ApiSite) -> None:
    """Before any change the version row does not exist; it is created before being locked, so
    two first changes queue instead of both reading version 0 (#130)."""
    now = api_site.clock.now()
    async with api_site.database.transaction() as first:
        assert await settings._locked_version(first, now) == 0

        async def second() -> int:
            async with api_site.database.transaction() as other:
                return await settings._locked_version(other, now)

        waiting = asyncio.create_task(second())
        done, _ = await asyncio.wait({waiting}, timeout=0.5)
        assert done == set()
    assert await asyncio.wait_for(waiting, timeout=5) == 0


@pytest.mark.req("FR-WS-022")
async def test_giving_the_current_value_changes_nothing_and_writes_nothing(
    api_site: ApiSite,
) -> None:
    await api_site.person("root", platform_admin=True)
    async with await api_site.session("root") as root:
        before = await root.get(SETTINGS)
        same = await root.patch(SETTINGS, json={"workspace_creation": "platform_admins"})
        assert same.headers["ETag"] == before.headers["ETag"]
    assert await events(api_site) == []


@pytest.mark.req("FR-WS-022")
async def test_a_read_only_token_may_not_create_a_workspace(api_site: ApiSite) -> None:
    await api_site.person("root", platform_admin=True)
    async with await api_site.session("root") as root:
        await root.patch(SETTINGS, json={"workspace_creation": "everyone"})
    async with await api_site.token("root", ["read"]) as reader:
        assert (await reader.get("/api/v1/me")).json()["may_create_workspaces"] is False
    async with await api_site.token("root", ["read", "write"]) as writer:
        assert (await writer.get("/api/v1/me")).json()["may_create_workspaces"] is True
