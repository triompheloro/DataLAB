# SPDX-License-Identifier: AGPL-3.0-or-later
"""Users and groups through the API (WP-M1-12 part 4; FR-WS-020, -021; #57, decision 14)."""

import uuid
from typing import Any

import pytest
from datalab_api.db import tables
from sqlalchemy import insert, select

from .conftest import ApiSite, assert_conforms

pytestmark = pytest.mark.anyio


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


async def share(site: ApiSite, admin: str, *names: str) -> str:
    """A workspace administered by `admin`, with `names` as viewers."""
    async with await site.session(admin) as client:
        workspace_id: str = (
            await client.post("/api/v1/workspaces", json={"name": "Shared"})
        ).json()["id"]
        for name in names:
            await client.put(
                f"/api/v1/workspaces/{workspace_id}/members/{site.users[name]}",
                json={"principal_type": "user", "role": "viewer"},
            )
    return workspace_id


@pytest.mark.req("FR-WS-020")
async def test_the_directory_shows_only_people_who_share_a_workspace(api_site: ApiSite) -> None:
    await api_site.person("ada", platform_admin=True)
    bob_id = await api_site.person("bob")
    await api_site.person("carol")
    dan_id = await api_site.person("dan")
    await share(api_site, "ada", "bob")
    async with await api_site.session("bob") as bob:
        listed = await bob.get("/api/v1/users")
        assert_conforms(listed, "GET", "/api/v1/users")
        names = {item["display_name"] for item in listed.json()["items"]}
        assert names == {"ada", "bob"}
        assert (await bob.get(f"/api/v1/users/{dan_id}")).status_code == 404
        assert (await bob.get(f"/api/v1/users/{bob_id}")).status_code == 200
    async with await api_site.session("ada") as ada:
        everyone = {
            item["display_name"] for item in (await ada.get("/api/v1/users")).json()["items"]
        }
    assert everyone == {"ada", "bob", "carol", "dan"}


@pytest.mark.req("FR-WS-020")
async def test_membership_through_a_group_counts_in_the_directory(api_site: ApiSite) -> None:
    await api_site.person("ada", platform_admin=True)
    bob_id = await api_site.person("bob")
    await api_site.person("carol")
    workspace_id = await share(api_site, "ada", "carol")
    async with await api_site.session("ada") as ada:
        group_id = (await ada.post("/api/v1/groups", json={"name": "team"})).json()["id"]
        assert (await ada.put(f"/api/v1/groups/{group_id}/members/{bob_id}")).status_code == 204
        await ada.put(
            f"/api/v1/workspaces/{workspace_id}/members/{group_id}",
            json={"principal_type": "group", "role": "viewer"},
        )
    async with await api_site.session("bob") as bob:
        names = {item["display_name"] for item in (await bob.get("/api/v1/users")).json()["items"]}
        groups = [item["name"] for item in (await bob.get("/api/v1/groups")).json()["items"]]
    assert names == {"ada", "bob", "carol"}
    assert groups == ["team"]


@pytest.mark.req("FR-WS-021")
async def test_deactivation_ends_sessions_and_tokens_before_it_answers(api_site: ApiSite) -> None:
    await api_site.person("ada", platform_admin=True)
    bob_id = await api_site.person("bob")
    bob = await api_site.session("bob")
    script = await api_site.token("bob", ["read"])
    async with await api_site.session("ada") as ada:
        answer = await ada.post(f"/api/v1/users/{bob_id}/deactivate")
        assert answer.status_code == 200
        assert answer.json()["status"] == "deactivated"
        async with api_site.database.transaction() as connection:
            open_sessions = (
                await connection.execute(
                    select(tables.session.c.id).where(
                        tables.session.c.user_id == bob_id, tables.session.c.revoked_at.is_(None)
                    )
                )
            ).all()
            live_tokens = (
                await connection.execute(
                    select(tables.api_token.c.id).where(
                        tables.api_token.c.user_id == bob_id,
                        tables.api_token.c.revoked_at.is_(None),
                    )
                )
            ).all()
        assert (open_sessions, live_tokens) == ([], [])
        assert (await ada.post(f"/api/v1/users/{bob_id}/deactivate")).status_code == 200
        assert (await ada.post(f"/api/v1/users/{bob_id}/reactivate")).json()["status"] == "active"
    async with bob, script:
        # Reactivation lets bob sign in again; what deactivation ended stays ended.
        assert (await bob.get("/api/v1/me")).status_code == 401
        assert (await script.get("/api/v1/me")).status_code == 401
    assert len(await events(api_site, "user.deactivated")) == 1
    assert len(await events(api_site, "user.reactivated")) == 1


@pytest.mark.req("FR-WS-021")
async def test_the_last_platform_administrator_keeps_the_role(api_site: ApiSite) -> None:
    ada_id = await api_site.person("ada", platform_admin=True)
    async with await api_site.session("ada") as ada:
        assert (await ada.post(f"/api/v1/users/{ada_id}/deactivate")).status_code == 409
        unflag = await ada.patch(f"/api/v1/users/{ada_id}", json={"is_platform_admin": False})
        assert unflag.status_code == 409
        bob_id = await api_site.person("bob")
        flagged = await ada.patch(f"/api/v1/users/{bob_id}", json={"is_platform_admin": True})
        assert flagged.json()["is_platform_admin"] is True
        assert (await ada.post(f"/api/v1/users/{ada_id}/deactivate")).status_code == 200
    [changed] = await events(api_site, "user.platform_admin_changed")
    assert changed.details == {"user_id": str(bob_id), "enabled": True}


@pytest.mark.req("FR-WS-020")
async def test_attributes_are_set_and_removed_and_federated_ones_are_read_only(
    api_site: ApiSite,
) -> None:
    await api_site.person("ada", platform_admin=True)
    bob_id = await api_site.person("bob")
    async with api_site.database.transaction() as connection:
        await connection.execute(
            insert(tables.user_attribute).values(
                user_id=bob_id, name="department", value="sales", source="identity_provider"
            )
        )
    async with await api_site.session("ada") as ada:
        path = f"/api/v1/users/{bob_id}"
        assert (await ada.patch(path, json={"attributes": {"region": "emea"}})).status_code == 200
        assert (await ada.patch(path, json={"attributes": {"region": None}})).status_code == 200
        assert (await ada.patch(path, json={"attributes": {"department": "x"}})).status_code == 409
        assert (await ada.patch(path, json={"attributes": {"Bad-Name": "x"}})).status_code == 400
    async with api_site.database.transaction() as connection:
        left = dict(
            (
                await connection.execute(
                    select(tables.user_attribute.c.name, tables.user_attribute.c.value).where(
                        tables.user_attribute.c.user_id == bob_id
                    )
                )
            ).all()
        )
    assert left == {"department": "sales"}
    changes = await events(api_site, "user.attribute_changed")
    assert [event.details["attribute"] for event in changes] == ["region", "region"]


@pytest.mark.req("FR-WS-021")
async def test_a_deactivated_users_objects_are_reassigned(api_site: ApiSite) -> None:
    await api_site.person("ada", platform_admin=True)
    bob_id = await api_site.person("bob")
    carol_id = await api_site.person("carol")
    dan_id = await api_site.person("dan")
    workspace_id = uuid.UUID(await share(api_site, "ada", "bob"))
    async with await api_site.session("ada") as ada:
        # ada created the workspace; she leaves it to dan so that she is not a member.
        await ada.put(
            f"/api/v1/workspaces/{workspace_id}/members/{dan_id}",
            json={"principal_type": "user", "role": "administrator"},
        )
        left = await ada.delete(
            f"/api/v1/workspaces/{workspace_id}/members/{api_site.users['ada']}"
        )
        assert left.status_code == 204
    objects = [uuid.uuid7(), uuid.uuid7()]
    async with api_site.database.transaction() as connection:
        for object_id in objects:
            await connection.execute(
                insert(tables.object_).values(
                    id=object_id,
                    workspace_id=workspace_id,
                    type="dashboard",
                    name="d",
                    owner_id=bob_id,
                )
            )
    async with await api_site.session("ada") as ada:
        await ada.post(f"/api/v1/users/{bob_id}/deactivate")
        # Neither carol nor ada belongs to the workspace yet: nothing moves (decision 16).
        for owner in (carol_id, api_site.users["ada"]):
            refused = await ada.post(
                f"/api/v1/users/{bob_id}/reassign", json={"owner_id": str(owner)}
            )
            assert refused.status_code == 409
        async with await api_site.session("dan") as dan:
            await dan.put(
                f"/api/v1/workspaces/{workspace_id}/members/{carol_id}",
                json={"principal_type": "user", "role": "editor"},
            )
        moved = await ada.post(f"/api/v1/users/{bob_id}/reassign", json={"owner_id": str(carol_id)})
        assert moved.json() == {"count": 2}
        to_inactive = await ada.post(
            f"/api/v1/users/{carol_id}/reassign", json={"owner_id": str(bob_id)}
        )
        assert to_inactive.status_code == 409
    async with api_site.database.transaction() as connection:
        owners = set((await connection.execute(select(tables.object_.c.owner_id))).scalars())
    assert owners == {carol_id}
    changes = await events(api_site, "object.owner_changed")
    assert {event.object_id for event in changes} == set(objects)
    assert {event.workspace_id for event in changes} == {workspace_id}


@pytest.mark.req("FR-WS-020")
async def test_a_platform_administrator_manages_local_groups(api_site: ApiSite) -> None:
    await api_site.person("ada", platform_admin=True)
    bob_id = await api_site.person("bob")
    workspace_id = await share(api_site, "ada")
    async with await api_site.session("ada") as ada:
        created = await ada.post("/api/v1/groups", json={"name": "analysts"})
        assert created.status_code == 201
        assert_conforms(created, "POST", "/api/v1/groups")
        group_id = created.json()["id"]
        assert (await ada.post("/api/v1/groups", json={"name": "analysts"})).status_code == 409
        renamed = await ada.patch(f"/api/v1/groups/{group_id}", json={"name": "analysts-emea"})
        assert renamed.json()["name"] == "analysts-emea"
        assert (await ada.put(f"/api/v1/groups/{group_id}/members/{bob_id}")).status_code == 204
        await ada.put(
            f"/api/v1/workspaces/{workspace_id}/members/{group_id}",
            json={"principal_type": "group", "role": "editor"},
        )
        assert (await ada.delete(f"/api/v1/groups/{group_id}")).status_code == 204
        members = (await ada.get(f"/api/v1/workspaces/{workspace_id}/members")).json()["items"]
    assert [item["principal_type"] for item in members] == ["user"]
    assert len(await events(api_site, "group.created")) == 1
    assert len(await events(api_site, "group.member_added")) == 1
    assert len(await events(api_site, "group.deleted")) == 1


@pytest.mark.req("FR-WS-020")
async def test_a_federated_group_is_changed_at_the_identity_provider_only(
    api_site: ApiSite,
) -> None:
    await api_site.person("ada", platform_admin=True)
    bob_id = await api_site.person("bob")
    group_id = uuid.uuid7()
    async with api_site.database.transaction() as connection:
        await connection.execute(
            insert(tables.group).values(id=group_id, name="sso", origin="federated")
        )
    async with await api_site.session("ada") as ada:
        assert (
            await ada.patch(f"/api/v1/groups/{group_id}", json={"name": "x"})
        ).status_code == 403
        assert (await ada.delete(f"/api/v1/groups/{group_id}")).status_code == 403
        added = await ada.put(f"/api/v1/groups/{group_id}/members/{bob_id}")
        assert added.status_code == 403


@pytest.mark.req("FR-WS-020")
async def test_a_refused_change_by_someone_else_is_audited(api_site: ApiSite) -> None:
    await api_site.person("ada", platform_admin=True)
    bob_id = await api_site.person("bob")
    async with await api_site.session("bob") as bob:
        assert (await bob.post(f"/api/v1/users/{bob_id}/deactivate")).status_code == 403
        assert (await bob.post("/api/v1/groups", json={"name": "mine"})).status_code == 403
    [deactivation] = await events(api_site, "user.deactivated")
    [creation] = await events(api_site, "group.created")
    assert (deactivation.outcome, creation.outcome) == ("denied", "denied")


@pytest.mark.req("FR-WS-020")
async def test_a_token_bound_to_a_workspace_sees_only_its_people(api_site: ApiSite) -> None:
    await api_site.person("ada", platform_admin=True)
    await api_site.person("bob")
    await api_site.person("carol")
    first = uuid.UUID(await share(api_site, "ada", "bob"))
    await share(api_site, "ada", "carol")
    async with (
        await api_site.token("ada", ["read"], workspace_id=first) as bound,
        await api_site.token("ada", ["read"]) as unbound,
    ):
        seen = {item["display_name"] for item in (await bound.get("/api/v1/users")).json()["items"]}
        everyone = (await unbound.get("/api/v1/users")).json()["items"]
    assert seen == {"ada", "bob"}
    assert {item["display_name"] for item in everyone} == {"ada", "bob", "carol"}


@pytest.mark.req("FR-WS-020")
async def test_a_platform_token_needs_the_admin_scope(api_site: ApiSite) -> None:
    await api_site.person("ada", platform_admin=True)
    bob_id = await api_site.person("bob")
    async with (
        await api_site.token("ada", ["read", "write"]) as plain,
        await api_site.token("ada", ["admin"]) as admin,
    ):
        assert (await plain.post(f"/api/v1/users/{bob_id}/deactivate")).status_code == 403
        assert (await admin.post(f"/api/v1/users/{bob_id}/deactivate")).status_code == 200
