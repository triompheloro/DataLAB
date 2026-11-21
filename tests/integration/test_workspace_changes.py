# SPDX-License-Identifier: AGPL-3.0-or-later
"""Changing and deleting workspaces, members and roles, idempotent creation, and the audit of
refusals (WP-M1-12 parts 1 and 2; resources.md, "Workspaces"; #57)."""

import uuid
from typing import Any

import httpx
import pytest
from datalab_api.db import tables
from sqlalchemy import insert, select

from .conftest import ApiSite, assert_conforms

pytestmark = pytest.mark.anyio
MEMBERS = "/api/v1/workspaces/{workspace_id}/members"


async def team(site: ApiSite) -> tuple[str, httpx.AsyncClient]:
    """A workspace administered by ada (a platform administrator), with its id."""
    await site.person("ada", platform_admin=True)
    async with await site.session("ada") as ada:
        created = await ada.post("/api/v1/workspaces", json={"name": "Team"})
    return created.json()["id"], await site.session("ada")


async def events(site: ApiSite, name: str) -> list[Any]:
    async with site.database.transaction() as connection:
        return list(
            (
                await connection.execute(
                    select(tables.audit_event)
                    .where(tables.audit_event.c.event == name)
                    .order_by(tables.audit_event.c.seq)
                )
            ).all()
        )


@pytest.mark.req("FR-WS-022")
async def test_a_refused_creation_is_audited(api_site: ApiSite) -> None:
    bob_id = await api_site.person("bob")
    async with await api_site.session("bob") as bob:
        assert (await bob.post("/api/v1/workspaces", json={"name": "X"})).status_code == 403
    [denied] = await events(api_site, "workspace.created")
    assert (denied.outcome, denied.actor_id, denied.workspace_id) == ("denied", bob_id, None)


@pytest.mark.req("FR-WS-023")
async def test_an_administrator_adds_changes_and_removes_members(api_site: ApiSite) -> None:
    workspace_id, ada = await team(api_site)
    bob_id = await api_site.person("bob")
    async with ada:
        members = f"/api/v1/workspaces/{workspace_id}/members"
        added = await ada.put(
            f"{members}/{bob_id}", json={"principal_type": "user", "role": "viewer"}
        )
        assert added.status_code == 200, added.text
        assert_conforms(added, "PUT", MEMBERS + "/{principal_id}")
        assert added.json() == {
            "principal_id": str(bob_id),
            "principal_type": "user",
            "name": "bob",
            "role": "viewer",
        }
        again = await ada.put(
            f"{members}/{bob_id}", json={"principal_type": "user", "role": "viewer"}
        )
        assert again.status_code == 200
        changed = await ada.put(
            f"{members}/{bob_id}", json={"principal_type": "user", "role": "editor"}
        )
        assert changed.json()["role"] == "editor"
        listed = await ada.get(members)
        assert_conforms(listed, "GET", MEMBERS)
        assert {(item["name"], item["role"]) for item in listed.json()["items"]} == {
            ("ada", "administrator"),
            ("bob", "editor"),
        }
        assert (await ada.delete(f"{members}/{bob_id}")).status_code == 204
        assert (await ada.delete(f"{members}/{bob_id}")).status_code == 404
    assert len(await events(api_site, "workspace.member_added")) == 1  # the repeat changed nothing
    [role] = await events(api_site, "workspace.role_changed")
    assert role.details == {
        "principal_id": str(bob_id),
        "principal_type": "user",
        "role": "editor",
        "previous_role": "viewer",
    }
    [removed] = await events(api_site, "workspace.member_removed")
    assert removed.details["previous_role"] == "editor"


@pytest.mark.req("FR-WS-023")
async def test_a_group_member_sees_the_workspace_with_the_groups_role(api_site: ApiSite) -> None:
    workspace_id, ada = await team(api_site)
    bob_id = await api_site.person("bob")
    await api_site.person("carol")
    group_id = uuid.uuid7()
    async with api_site.database.transaction() as connection:
        await connection.execute(
            insert(tables.group).values(id=group_id, name="analysts", origin="local")
        )
        await connection.execute(
            insert(tables.group_member).values(group_id=group_id, user_id=bob_id)
        )
    async with ada:
        put = await ada.put(
            f"/api/v1/workspaces/{workspace_id}/members/{group_id}",
            json={"principal_type": "group", "role": "editor"},
        )
        assert put.json()["name"] == "analysts"
    async with await api_site.session("bob") as bob:
        items = (await bob.get("/api/v1/workspaces")).json()["items"]
        # In order of creation: the team was made before bob's account.
        assert [(item["name"], item["my_role"]) for item in items] == [
            ("Team", "editor"),
            ("bob (personal)", "administrator"),
        ]
    async with await api_site.session("carol") as carol:
        items = (await carol.get("/api/v1/workspaces")).json()["items"]
        assert [item["name"] for item in items] == ["carol (personal)"]


@pytest.mark.req("FR-WS-023")
@pytest.mark.parametrize("how", ["demote", "remove"])
async def test_the_last_administrator_stays(api_site: ApiSite, how: str) -> None:
    workspace_id, ada = await team(api_site)
    ada_id = api_site.users["ada"]
    async with ada:
        path = f"/api/v1/workspaces/{workspace_id}/members/{ada_id}"
        if how == "demote":
            answer = await ada.put(path, json={"principal_type": "user", "role": "editor"})
        else:
            answer = await ada.delete(path)
        assert answer.status_code == 409
        assert answer.json()["code"] == "conflict"
        roles = (await ada.get(f"/api/v1/workspaces/{workspace_id}/members")).json()["items"]
    assert [item["role"] for item in roles] == ["administrator"]


@pytest.mark.req("FR-WS-023")
async def test_an_administrator_through_a_group_counts_and_a_deactivated_one_does_not(
    api_site: ApiSite,
) -> None:
    workspace_id, ada = await team(api_site)
    bob_id = await api_site.person("bob")
    carol_id = await api_site.person("carol")
    group_id = uuid.uuid7()
    async with api_site.database.transaction() as connection:
        await connection.execute(
            insert(tables.group).values(id=group_id, name="admins", origin="local")
        )
        await connection.execute(
            insert(tables.group_member).values(group_id=group_id, user_id=bob_id)
        )
    base = f"/api/v1/workspaces/{workspace_id}/members"
    async with ada:
        body = {"principal_type": "group", "role": "administrator"}
        assert (await ada.put(f"{base}/{group_id}", json=body)).status_code == 200
        body = {"principal_type": "user", "role": "administrator"}
        assert (await ada.put(f"{base}/{carol_id}", json=body)).status_code == 200
        # Bob administers through the group: ada may leave.
        assert (await ada.delete(f"{base}/{api_site.users['ada']}")).status_code == 204
    async with api_site.database.transaction() as connection:
        await connection.execute(
            tables.user.update().where(tables.user.c.id == carol_id).values(status="deactivated")
        )
    async with await api_site.session("bob") as bob:
        # Carol is deactivated: without the group, nobody active would administer it.
        answer = await bob.delete(f"{base}/{group_id}")
    assert answer.status_code == 409


@pytest.mark.req("FR-WS-024")
async def test_a_personal_workspace_takes_no_member_no_new_name_and_is_not_deleted(
    api_site: ApiSite,
) -> None:
    await api_site.person("bob")
    carol_id = await api_site.person("carol")
    async with await api_site.session("bob") as bob:
        mine = (await bob.get("/api/v1/workspaces")).json()["items"][0]["id"]
        put = await bob.put(
            f"/api/v1/workspaces/{mine}/members/{carol_id}",
            json={"principal_type": "user", "role": "viewer"},
        )
        renamed = await bob.patch(f"/api/v1/workspaces/{mine}", json={"name": "Shared now"})
        described = await bob.patch(f"/api/v1/workspaces/{mine}", json={"description": "notes"})
        deleted = await bob.delete(f"/api/v1/workspaces/{mine}")
    assert (put.status_code, renamed.status_code, deleted.status_code) == (403, 403, 403)
    assert described.status_code == 200
    assert [event.outcome for event in await events(api_site, "workspace.member_added")] == [
        "denied"
    ]
    assert [event.outcome for event in await events(api_site, "workspace.deleted")] == ["denied"]


async def test_a_rename_changes_the_etag_and_a_stale_one_is_refused(api_site: ApiSite) -> None:
    workspace_id, ada = await team(api_site)
    path = f"/api/v1/workspaces/{workspace_id}"
    async with ada:
        renamed = await ada.patch(path, json={"name": "Sales"}, headers={"If-Match": 'W/"1"'})
        assert renamed.status_code == 200
        assert_conforms(renamed, "PATCH", "/api/v1/workspaces/{workspace_id}")
        assert renamed.headers["ETag"] == renamed.json()["etag"] == 'W/"2"'
        stale = await ada.patch(path, json={"name": "Again"}, headers={"If-Match": 'W/"1"'})
        assert stale.status_code == 412
        assert stale.headers["ETag"] == 'W/"2"'
        cleared = await ada.patch(path, json={"description": None})
        assert cleared.json()["description"] == ""
        unchanged = await ada.patch(path, json={"name": "Sales"})
        assert unchanged.json()["etag"] == 'W/"2"'
        assert (await ada.patch(path, json={"name": None})).status_code == 400
        assert (await ada.get(path)).json()["name"] == "Sales"
    [setting] = await events(api_site, "settings.changed")
    assert setting.details == {"setting": "workspace.name"}


async def test_an_editor_may_not_rename_and_the_refusal_is_audited(api_site: ApiSite) -> None:
    workspace_id, ada = await team(api_site)
    bob_id = await api_site.person("bob")
    async with ada:
        body = {"principal_type": "user", "role": "editor"}
        await ada.put(f"/api/v1/workspaces/{workspace_id}/members/{bob_id}", json=body)
    async with await api_site.session("bob") as bob:
        answer = await bob.patch(f"/api/v1/workspaces/{workspace_id}", json={"name": "Mine"})
    assert answer.status_code == 403
    [denied] = await events(api_site, "settings.changed")
    assert (denied.outcome, denied.workspace_id) == ("denied", uuid.UUID(workspace_id))


async def test_deleting_a_workspace_removes_it_and_its_content(api_site: ApiSite) -> None:
    workspace_id, ada = await team(api_site)
    async with api_site.database.transaction() as connection:
        await connection.execute(
            insert(tables.folder).values(
                id=uuid.uuid7(), workspace_id=uuid.UUID(workspace_id), name="f"
            )
        )
    async with ada:
        stale = await ada.delete(
            f"/api/v1/workspaces/{workspace_id}", headers={"If-Match": 'W/"9"'}
        )
        assert stale.status_code == 412
        assert (await ada.delete(f"/api/v1/workspaces/{workspace_id}")).status_code == 204
        assert (await ada.get(f"/api/v1/workspaces/{workspace_id}")).status_code == 404
    async with api_site.database.transaction() as connection:
        left = (
            await connection.execute(
                select(tables.folder.c.id).where(
                    tables.folder.c.workspace_id == uuid.UUID(workspace_id)
                )
            )
        ).all()
    assert left == []
    [deleted] = await events(api_site, "workspace.deleted")
    assert deleted.outcome == "success"


async def test_deleting_needs_a_recent_authentication(api_site: ApiSite) -> None:
    workspace_id, ada = await team(api_site)
    api_site.clock.advance(11 * 60)
    async with ada:
        answer = await ada.delete(f"/api/v1/workspaces/{workspace_id}")
    assert answer.status_code == 403
    assert answer.json()["code"] == "reauthentication_required"


async def test_a_repeated_creation_with_its_key_gets_the_first_answer(api_site: ApiSite) -> None:
    await api_site.person("ada", platform_admin=True)
    async with await api_site.session("ada") as ada:
        key = {"Idempotency-Key": "create-sales-1"}
        first = await ada.post("/api/v1/workspaces", json={"name": "Sales"}, headers=key)
        second = await ada.post("/api/v1/workspaces", json={"name": "Sales"}, headers=key)
        other = await ada.post("/api/v1/workspaces", json={"name": "Other"}, headers=key)
        fresh = await ada.post(
            "/api/v1/workspaces", json={"name": "Sales"}, headers={"Idempotency-Key": "2"}
        )
    api_site.clock.advance(25 * 3600)
    async with await api_site.session("ada") as ada:
        later = await ada.post("/api/v1/workspaces", json={"name": "Sales"}, headers=key)
    assert (first.status_code, second.status_code, other.status_code) == (201, 201, 409)
    assert second.json() == first.json()
    assert second.headers["Location"] == first.headers["Location"]
    assert fresh.json()["id"] != first.json()["id"]
    assert later.status_code == 201
    assert later.json()["id"] not in (first.json()["id"], fresh.json()["id"])
    assert len(await events(api_site, "workspace.created")) == 3


async def test_a_refused_creation_leaves_its_key_free(api_site: ApiSite) -> None:
    await api_site.person("bob")
    async with await api_site.session("bob") as bob:
        key = {"Idempotency-Key": "k"}
        assert (
            await bob.post("/api/v1/workspaces", json={"name": "X"}, headers=key)
        ).status_code == 403
        async with api_site.database.transaction() as connection:
            await connection.execute(
                insert(tables.platform_setting).values(
                    name="workspace_creation", value="everyone", updated_at=api_site.clock.now()
                )
            )
        assert (
            await bob.post("/api/v1/workspaces", json={"name": "X"}, headers=key)
        ).status_code == 201


@pytest.mark.parametrize("key", ["", "x" * 256, "with space", "tab\there"])
async def test_an_invalid_key_is_malformed(api_site: ApiSite, key: str) -> None:
    await api_site.person("ada", platform_admin=True)
    async with await api_site.session("ada") as ada:
        answer = await ada.post(
            "/api/v1/workspaces",
            json={"name": "X"},
            headers={"Idempotency-Key": key},
        )
    assert answer.status_code == 400


async def test_a_member_is_added_by_its_kind(api_site: ApiSite) -> None:
    workspace_id, ada = await team(api_site)
    bob_id = await api_site.person("bob")
    async with ada:
        wrong = await ada.put(
            f"/api/v1/workspaces/{workspace_id}/members/{bob_id}",
            json={"principal_type": "group", "role": "viewer"},
        )
        nobody = await ada.put(
            f"/api/v1/workspaces/{workspace_id}/members/{uuid.uuid7()}",
            json={"principal_type": "user", "role": "viewer"},
        )
    assert (wrong.status_code, nobody.status_code) == (404, 404)
