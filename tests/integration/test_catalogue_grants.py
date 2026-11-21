# SPDX-License-Identifier: AGPL-3.0-or-later
"""Direct grants on objects and folders (WP-M1-13 part b; FR-WS-032; #63, decision 9)."""

import uuid

import pytest
from datalab_api.db import tables
from sqlalchemy import insert, select

from .conftest import ApiSite, assert_conforms
from .test_catalogue_objects import an_object, folder, team

pytestmark = pytest.mark.anyio


def grant(principal: uuid.UUID, level: str, kind: str = "user") -> dict[str, str]:
    return {"principal_id": str(principal), "principal_type": kind, "level": level}


@pytest.mark.req("FR-WS-032")
async def test_a_manager_replaces_an_objects_grants(api_site: ApiSite) -> None:
    workspace_id, people = await team(api_site)
    report = await an_object(api_site, workspace_id, people["ada"])
    path = f"/api/v1/objects/{report}/permissions"
    async with await api_site.session("carol") as carol:
        assert (
            await carol.patch(f"/api/v1/objects/{report}", json={"name": "x"})
        ).status_code == 403
    async with await api_site.session("ada") as ada:
        empty = await ada.get(path)
        assert_conforms(empty, "GET", "/api/v1/objects/{object_id}/permissions")
        assert empty.json()["items"] == []
        given = await ada.put(
            path,
            json={"items": [grant(people["carol"], "edit")]},
            headers={"If-Match": empty.headers["ETag"]},
        )
        assert given.status_code == 200
        assert given.json()["items"] == [grant(people["carol"], "edit")]
        stale = await ada.put(path, json={"items": []}, headers={"If-Match": empty.headers["ETag"]})
        assert stale.status_code == 412
        assert stale.headers["ETag"] == given.headers["ETag"]
    async with await api_site.session("carol") as carol:
        # The grant raises the viewer to `edit` on that object only.
        assert (
            await carol.patch(f"/api/v1/objects/{report}", json={"name": "x"})
        ).status_code == 200
    async with await api_site.session("ada") as ada:
        assert (await ada.put(path, json={"items": []})).status_code == 200
    async with api_site.database.transaction() as connection:
        changes = (
            await connection.execute(
                select(tables.audit_event.c.event, tables.audit_event.c.details)
                .where(tables.audit_event.c.event.like("permission.%"))
                .order_by(tables.audit_event.c.seq)
            )
        ).all()
    granted = {
        "target_id": str(report),
        "target_type": "object",
        "principal_id": str(people["carol"]),
        "principal_type": "user",
        "level": "edit",
    }
    assert changes == [("permission.granted", granted), ("permission.revoked", granted)]


@pytest.mark.req("FR-WS-032")
async def test_a_folder_grant_is_inherited_by_its_content(api_site: ApiSite) -> None:
    workspace_id, people = await team(api_site)
    async with await api_site.session("ada") as ada:
        top = await folder(ada, workspace_id, "Top")
        inner = await folder(ada, workspace_id, "Inner", top)
        report = await an_object(api_site, workspace_id, people["ada"], uuid.UUID(inner))
        answer = await ada.put(
            f"/api/v1/folders/{top}/permissions", json={"items": [grant(people["carol"], "manage")]}
        )
        assert answer.status_code == 200
    async with await api_site.session("carol") as carol:
        found = (await carol.get(f"/api/v1/objects/{report}")).json()
        assert found["my_permission"] == "manage"
        assert (await carol.get(f"/api/v1/folders/{inner}/permissions")).status_code == 200


@pytest.mark.req("FR-WS-032")
async def test_grants_go_to_members_of_the_workspace_only(api_site: ApiSite) -> None:
    workspace_id, people = await team(api_site)
    group_id = uuid.uuid7()
    async with api_site.database.transaction() as connection:
        await connection.execute(insert(tables.group).values(id=group_id, name="g", origin="local"))
    report = await an_object(api_site, workspace_id, people["ada"])
    path = f"/api/v1/objects/{report}/permissions"
    async with await api_site.session("ada") as ada:
        outsider = await ada.put(path, json={"items": [grant(people["dan"], "view")]})
        no_member_group = await ada.put(path, json={"items": [grant(group_id, "view", "group")]})
        twice = await ada.put(
            path, json={"items": [grant(people["bob"], "view"), grant(people["bob"], "edit")]}
        )
        assert (outsider.status_code, no_member_group.status_code, twice.status_code) == (
            409,
            409,
            400,
        )
        async with api_site.database.transaction() as connection:
            await connection.execute(
                insert(tables.workspace_member).values(
                    workspace_id=workspace_id,
                    principal_id=group_id,
                    principal_type="group",
                    role="viewer",
                )
            )
        member_group = await ada.put(path, json={"items": [grant(group_id, "edit", "group")]})
        assert member_group.status_code == 200


@pytest.mark.req("FR-WS-032")
async def test_only_a_manager_reads_or_changes_grants(api_site: ApiSite) -> None:
    workspace_id, people = await team(api_site)
    report = await an_object(api_site, workspace_id, people["ada"])
    path = f"/api/v1/objects/{report}/permissions"
    async with await api_site.session("bob") as bob:
        assert (await bob.get(path)).status_code == 403
        assert (
            await bob.put(path, json={"items": [grant(people["bob"], "manage")]})
        ).status_code == 403
    async with await api_site.session("dan") as dan:
        assert (await dan.get(path)).status_code == 404
    async with api_site.database.transaction() as connection:
        refused = (
            await connection.execute(
                select(tables.audit_event.c.outcome).where(
                    tables.audit_event.c.event == "permission.granted"
                )
            )
        ).all()
    assert refused == [("denied",)]
