# SPDX-License-Identifier: AGPL-3.0-or-later
"""Workspace secrets through the API (WP-M1-12 part 3; FR-NB-046; #57, decision 12)."""

import uuid

import pytest
from datalab_api.db import tables
from sqlalchemy import select

from .conftest import ApiSite, assert_conforms

pytestmark = pytest.mark.anyio
PLANTED = "Planted-Secret-Value-7731"
COLLECTION = "/api/v1/workspaces/{workspace_id}/secrets"


async def team(site: ApiSite, *members: tuple[str, str]) -> str:
    await site.person("ada", platform_admin=True)
    async with await site.session("ada") as ada:
        workspace_id: str = (await ada.post("/api/v1/workspaces", json={"name": "Team"})).json()[
            "id"
        ]
        for name, role in members:
            user_id = await site.person(name)
            await ada.put(
                f"/api/v1/workspaces/{workspace_id}/members/{user_id}",
                json={"principal_type": "user", "role": role},
            )
    return workspace_id


async def stored(site: ApiSite) -> list[bytes]:
    async with site.database.transaction() as connection:  # the schema owner: every row
        return [
            bytes(value)
            for value in (await connection.execute(select(tables.secret.c.value_enc))).scalars()
        ]


async def outcomes(site: ApiSite, event: str) -> list[str]:
    async with site.database.transaction() as connection:
        return list(
            (
                await connection.execute(
                    select(tables.audit_event.c.outcome)
                    .where(tables.audit_event.c.event == event)
                    .order_by(tables.audit_event.c.seq)
                )
            ).scalars()
        )


@pytest.mark.req("FR-NB-046")
async def test_an_editor_stores_a_secret_whose_value_is_never_given_back(
    api_site: ApiSite,
) -> None:
    workspace_id = await team(api_site, ("bob", "editor"))
    base = f"/api/v1/workspaces/{workspace_id}/secrets"
    async with await api_site.session("bob") as bob:
        put = await bob.put(f"{base}/WAREHOUSE_PASSWORD", json={"value": PLANTED})
        assert put.status_code == 200, put.text
        assert_conforms(put, "PUT", COLLECTION + "/{name}")
        assert set(put.json()) == {"name", "created_at", "updated_at"}
        listed = await bob.get(base)
        assert_conforms(listed, "GET", COLLECTION)
        assert [item["name"] for item in listed.json()["items"]] == ["WAREHOUSE_PASSWORD"]
        assert PLANTED not in put.text + listed.text
    [sealed] = await stored(api_site)
    assert PLANTED.encode() not in sealed
    assert await outcomes(api_site, "secret.created") == ["success"]


@pytest.mark.req("FR-NB-046")
async def test_a_value_is_replaced_and_then_deleted(api_site: ApiSite) -> None:
    workspace_id = await team(api_site)
    base = f"/api/v1/workspaces/{workspace_id}/secrets"
    async with await api_site.session("ada") as ada:
        first = (await ada.put(f"{base}/TOKEN", json={"value": "one"})).json()
        api_site.clock.advance(60)
        second = (await ada.put(f"{base}/TOKEN", json={"value": "two"})).json()
        assert second["created_at"] == first["created_at"]
        [before] = await stored(api_site)
        assert (await ada.delete(f"{base}/TOKEN")).status_code == 204
        assert (await ada.delete(f"{base}/TOKEN")).status_code == 404
        assert (await ada.get(base)).json()["items"] == []
    assert before
    assert await stored(api_site) == []
    assert await outcomes(api_site, "secret.replaced") == ["success"]
    assert await outcomes(api_site, "secret.deleted") == ["success"]


@pytest.mark.req("FR-NB-046")
async def test_a_viewer_manages_no_secret_and_the_refusal_is_audited(api_site: ApiSite) -> None:
    workspace_id = await team(api_site, ("carol", "viewer"))
    base = f"/api/v1/workspaces/{workspace_id}/secrets"
    async with await api_site.session("carol") as carol:
        assert (await carol.get(base)).status_code == 403
        assert (await carol.put(f"{base}/X", json={"value": "v"})).status_code == 403
    assert await outcomes(api_site, "secret.created") == ["denied"]
    assert await stored(api_site) == []


@pytest.mark.req("FR-NB-046")
async def test_the_secrets_of_one_workspace_stay_in_it(api_site: ApiSite) -> None:
    workspace_id = await team(api_site)
    async with await api_site.session("ada") as ada:
        other = (await ada.post("/api/v1/workspaces", json={"name": "Other"})).json()["id"]
        await ada.put(f"/api/v1/workspaces/{workspace_id}/secrets/A", json={"value": "a"})
        await ada.put(f"/api/v1/workspaces/{other}/secrets/B", json={"value": "b"})
        names = [
            item["name"]
            for item in (await ada.get(f"/api/v1/workspaces/{other}/secrets")).json()["items"]
        ]
        gone = await ada.delete(f"/api/v1/workspaces/{other}/secrets/A")
    assert names == ["B"]
    assert gone.status_code == 404
    await api_site.person("eve")
    async with await api_site.session("eve") as eve:
        assert (await eve.get(f"/api/v1/workspaces/{workspace_id}/secrets")).status_code == 404


@pytest.mark.parametrize("name", ["1START", "has-dash", "x" * 101, "sp%20ace"])
async def test_a_secret_name_is_a_variable_name(api_site: ApiSite, name: str) -> None:
    workspace_id = await team(api_site)
    async with await api_site.session("ada") as ada:
        answer = await ada.put(
            f"/api/v1/workspaces/{workspace_id}/secrets/{name}", json={"value": "v"}
        )
    assert answer.status_code == 400


@pytest.mark.parametrize(
    "body", [{"value": ""}, {"value": "x" * 65537}, {"value": "é" * 40000}, {"value": "v", "x": 1}]
)
async def test_an_invalid_value_is_refused(api_site: ApiSite, body: dict[str, object]) -> None:
    workspace_id = await team(api_site)
    async with await api_site.session("ada") as ada:
        answer = await ada.put(f"/api/v1/workspaces/{workspace_id}/secrets/X", json=body)
    assert answer.status_code == 400
    assert await stored(api_site) == []


async def test_a_deleted_workspace_takes_its_secrets_with_it(api_site: ApiSite) -> None:
    workspace_id = await team(api_site)
    async with await api_site.session("ada") as ada:
        await ada.put(f"/api/v1/workspaces/{workspace_id}/secrets/X", json={"value": "v"})
        assert (await ada.delete(f"/api/v1/workspaces/{workspace_id}")).status_code == 204
    assert await stored(api_site) == []
    async with api_site.database.transaction() as connection:
        keys = (
            await connection.execute(
                select(tables.encryption_key.c.key_id).where(
                    tables.encryption_key.c.workspace_id == uuid.UUID(workspace_id)
                )
            )
        ).all()
    assert keys == []
