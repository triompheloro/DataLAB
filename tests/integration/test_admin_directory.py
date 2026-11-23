# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a platform administrator reads of users and groups (WP-M1-34; FR-WS-020, -021; #132)."""

import uuid
from datetime import timedelta

import pytest
from datalab_api.auth.oidc import Identity
from datalab_api.auth.provisioning import provision
from datalab_api.db import tables
from sqlalchemy import insert

from .conftest import ApiSite, assert_conforms

pytestmark = pytest.mark.anyio


async def sign_in(site: ApiSite, name: str, *groups: str) -> None:
    """`name` signs in again through the identity provider, in `groups`."""
    identity = Identity(
        subject=name,
        email=f"{name}@example.org",
        name=name,
        groups=groups,
        session_id=None,
        two_factor=False,
        platform_admin=False,
    )
    async with site.database.transaction() as connection:
        await provision(
            connection, identity, origin="federated", now=site.clock.now(), address=None
        )


async def local_group(site: ApiSite, name: str, *members: uuid.UUID) -> uuid.UUID:
    group_id = uuid.uuid7()
    async with site.database.transaction() as connection:
        await connection.execute(
            insert(tables.group).values(id=group_id, name=name, origin="local")
        )
        for member in members:
            await connection.execute(
                insert(tables.group_member).values(group_id=group_id, user_id=member)
            )
    return group_id


@pytest.mark.req("FR-WS-020")
async def test_an_administrator_sees_origin_groups_and_last_sign_in(api_site: ApiSite) -> None:
    await api_site.person("ada", platform_admin=True)
    bob_id = await api_site.person("bob")
    team = await local_group(api_site, "team", bob_id)
    signed_in = api_site.clock.now()
    await sign_in(api_site, "bob", "sso")
    async with await api_site.session("ada") as ada:
        one = await ada.get(f"/api/v1/users/{bob_id}")
        assert_conforms(one, "GET", "/api/v1/users/{user_id}")
        listed = await ada.get("/api/v1/users")
        assert_conforms(listed, "GET", "/api/v1/users")
    details = one.json()["administration"]
    assert details["origin"] == "federated"
    assert [(g["name"], g["origin"]) for g in details["groups"]] == [
        ("sso", "federated"),
        ("team", "local"),
    ]
    assert details["groups"][1]["id"] == str(team)
    assert details["last_sign_in_at"] == signed_in.isoformat().replace("+00:00", "Z")
    [listed_bob] = [item for item in listed.json()["items"] if item["id"] == str(bob_id)]
    assert listed_bob["administration"] == details


@pytest.mark.req("FR-WS-020")
async def test_a_sign_in_updates_the_last_sign_in_and_a_new_user_has_none(
    api_site: ApiSite,
) -> None:
    await api_site.person("ada", platform_admin=True)
    bob_id = await api_site.person("bob")
    async with await api_site.session("ada") as ada:
        never = (await ada.get(f"/api/v1/users/{bob_id}")).json()["administration"]
        assert never == {"origin": "federated", "groups": [], "last_sign_in_at": None}
        await sign_in(api_site, "bob")
        first = (await ada.get(f"/api/v1/users/{bob_id}")).json()["administration"]
    assert first["last_sign_in_at"] is not None
    api_site.clock.advance(timedelta(days=2).total_seconds())
    await sign_in(api_site, "bob")
    async with await api_site.session("ada") as ada:
        later = (await ada.get(f"/api/v1/users/{bob_id}")).json()["administration"]
    assert later["last_sign_in_at"] == api_site.clock.now().isoformat().replace("+00:00", "Z")


@pytest.mark.req("FR-WS-020")
async def test_only_a_platform_administrator_sees_the_administration_details(
    api_site: ApiSite,
) -> None:
    ada_id = await api_site.person("ada", platform_admin=True)
    bob_id = await api_site.person("bob")
    async with await api_site.session("bob") as bob:
        own = (await bob.get(f"/api/v1/users/{bob_id}")).json()
        assert own["administration"] is None
        listed = (await bob.get("/api/v1/users")).json()["items"]
        assert all(item["administration"] is None for item in listed)
    async with (
        await api_site.token("ada", ["read"]) as reader,
        await api_site.token("ada", ["read", "admin"]) as administrator,
    ):
        assert (await reader.get(f"/api/v1/users/{ada_id}")).json()["administration"] is None
        seen = (await administrator.get(f"/api/v1/users/{ada_id}")).json()
        assert seen["administration"]["origin"] == "federated"


@pytest.mark.req("FR-WS-021")
async def test_the_user_operations_answer_with_the_administration_details(
    api_site: ApiSite,
) -> None:
    await api_site.person("ada", platform_admin=True)
    bob_id = await api_site.person("bob")
    await local_group(api_site, "team", bob_id)
    async with await api_site.session("ada") as ada:
        answer = await ada.post(f"/api/v1/users/{bob_id}/deactivate")
        assert_conforms(answer, "POST", "/api/v1/users/{user_id}/deactivate")
        changed = await ada.patch(
            f"/api/v1/users/{bob_id}", json={"attributes": {"region": "emea"}}
        )
    assert answer.json()["status"] == "deactivated"
    assert [g["name"] for g in answer.json()["administration"]["groups"]] == ["team"]
    assert changed.json()["administration"]["origin"] == "federated"


@pytest.mark.req("FR-WS-020")
async def test_an_administrator_lists_a_groups_members_page_by_page(api_site: ApiSite) -> None:
    await api_site.person("ada", platform_admin=True)
    members = [await api_site.person(name) for name in ("bob", "carol", "dan")]
    await api_site.person("erin")
    team = await local_group(api_site, "team", *members)
    await sign_in(api_site, "erin", "sso")
    async with await api_site.session("ada") as ada:
        first = await ada.get(f"/api/v1/groups/{team}/members", params={"limit": 2})
        assert_conforms(first, "GET", "/api/v1/groups/{group_id}/members")
        cursor = first.json()["next_cursor"]
        assert cursor is not None
        rest = (
            await ada.get(f"/api/v1/groups/{team}/members", params={"limit": 2, "cursor": cursor})
        ).json()
        groups = (await ada.get("/api/v1/groups")).json()["items"]
        [sso] = [g["id"] for g in groups if g["name"] == "sso"]
        federated = (await ada.get(f"/api/v1/groups/{sso}/members")).json()["items"]
    paged = [item["id"] for item in first.json()["items"] + rest["items"]]
    assert paged == sorted(str(member) for member in members)
    assert rest["next_cursor"] is None
    assert [item["display_name"] for item in federated] == ["erin"]
    assert federated[0]["administration"]["groups"][0]["name"] == "sso"


@pytest.mark.req("FR-WS-020")
async def test_a_groups_members_are_refused_to_anyone_else_and_an_unknown_group_is_not_found(
    api_site: ApiSite,
) -> None:
    await api_site.person("ada", platform_admin=True)
    bob_id = await api_site.person("bob")
    team = await local_group(api_site, "team", bob_id)
    async with await api_site.session("bob") as bob:
        assert (await bob.get(f"/api/v1/groups/{team}/members")).status_code == 403
    async with await api_site.token("ada", ["read"]) as reader:
        assert (await reader.get(f"/api/v1/groups/{team}/members")).status_code == 403
    async with await api_site.session("ada") as ada:
        missing = await ada.get(f"/api/v1/groups/{uuid.uuid7()}/members")
    assert missing.status_code == 404
