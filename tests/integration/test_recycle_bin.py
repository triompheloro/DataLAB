# SPDX-License-Identifier: AGPL-3.0-or-later
"""The recycle bin (WP-M1-13 part c; FR-VER-004; #63, decision 10)."""

import uuid
from datetime import timedelta
from typing import Any

import pytest
from datalab_api.catalogue import service as catalogue
from datalab_api.db import tables
from sqlalchemy import insert, select

from .conftest import ApiSite, assert_conforms
from .test_catalogue_objects import an_object, folder, team

pytestmark = pytest.mark.anyio


async def rows(site: ApiSite, table: Any, **where: Any) -> list[Any]:
    async with site.database.transaction() as connection:
        query = select(table).where(*(table.c[name] == value for name, value in where.items()))
        return list((await connection.execute(query)).all())


@pytest.mark.req("FR-VER-004")
async def test_a_deleted_object_leaves_listings_and_comes_back_where_it_was(
    api_site: ApiSite,
) -> None:
    workspace_id, people = await team(api_site)
    async with await api_site.session("ada") as ada:
        top = await folder(ada, workspace_id, "Top")
    report = await an_object(api_site, workspace_id, people["bob"], uuid.UUID(top))
    bin_path = f"/api/v1/workspaces/{workspace_id}/recycle-bin"
    async with await api_site.session("ada") as ada:
        assert (await ada.delete(f"/api/v1/objects/{report}")).status_code == 204
        listed = (
            await ada.get("/api/v1/objects", params={"workspace_id": str(workspace_id)})
        ).json()
        assert listed["items"] == []
        assert (await ada.get(f"/api/v1/objects/{report}")).status_code == 404
        binned = await ada.get(bin_path)
        assert_conforms(binned, "GET", "/api/v1/workspaces/{workspace_id}/recycle-bin")
        [item] = binned.json()["items"]
        assert item["id"] == str(report)
        deleted = item["deleted_at"]
        assert item["purge_at"] > deleted
        restored = await ada.post(f"/api/v1/objects/{report}/restore")
        assert restored.status_code == 200
        back = (await ada.get(f"/api/v1/objects/{report}")).json()
    assert back["folder_id"] == top
    [event] = await rows(api_site, tables.audit_event, event="object.restored")
    assert event.details == {"folder_id": top}


@pytest.mark.req("FR-VER-004")
async def test_an_editor_restores_only_their_own_and_a_viewer_nothing(api_site: ApiSite) -> None:
    workspace_id, people = await team(api_site)
    mine = await an_object(api_site, workspace_id, people["bob"])
    theirs = await an_object(api_site, workspace_id, people["ada"])
    async with await api_site.session("ada") as ada:
        for object_id in (mine, theirs):
            await ada.delete(f"/api/v1/objects/{object_id}")
    bin_path = f"/api/v1/workspaces/{workspace_id}/recycle-bin"
    async with await api_site.session("bob") as bob:
        seen = [item["id"] for item in (await bob.get(bin_path)).json()["items"]]
        assert seen == [str(mine)]
        assert (await bob.post(f"/api/v1/objects/{theirs}/restore")).status_code == 403
        assert (await bob.post(f"/api/v1/objects/{mine}/restore")).status_code == 200
    async with await api_site.session("carol") as carol:
        assert (await carol.get(bin_path)).status_code == 403
        assert (await carol.delete(f"/api/v1/objects/{theirs}/purge")).status_code == 403
    async with await api_site.session("dan") as dan:
        assert (await dan.get(bin_path)).status_code == 404
        assert (await dan.post(f"/api/v1/objects/{theirs}/restore")).status_code == 404


@pytest.mark.req("FR-VER-004")
async def test_a_purge_removes_the_row_its_grants_and_the_types_rows(api_site: ApiSite) -> None:
    workspace_id, people = await team(api_site)
    report = await an_object(api_site, workspace_id, people["ada"])
    purged: list[uuid.UUID] = []

    async def purge(connection: Any, object_id: uuid.UUID) -> None:
        purged.append(object_id)

    types = catalogue.Registry()
    types.register("dashboard", catalogue.TypeBehaviour(purge=purge))
    app: Any = api_site.transport.app
    app.state.object_types = types
    async with api_site.database.transaction() as connection:
        await connection.execute(
            insert(tables.permission).values(
                id=uuid.uuid7(),
                workspace_id=workspace_id,
                target_id=report,
                target_type="object",
                principal_id=people["carol"],
                principal_type="user",
                level="edit",
            )
        )
    async with await api_site.session("ada") as ada:
        await ada.get(f"/api/v1/objects/{report}")
        await ada.put(f"/api/v1/me/favourites/{report}")
        # Only what is in the bin is purged.
        assert (await ada.delete(f"/api/v1/objects/{report}/purge")).status_code == 404
        await ada.delete(f"/api/v1/objects/{report}")
        assert (await ada.delete(f"/api/v1/objects/{report}/purge")).status_code == 204
    assert purged == [report]
    assert await rows(api_site, tables.object_, id=report) == []
    assert await rows(api_site, tables.permission, target_id=report) == []
    assert await rows(api_site, tables.object_visit, object_id=report) == []
    assert await rows(api_site, tables.favourite, object_id=report) == []
    [event] = await rows(api_site, tables.audit_event, event="object.purged", outcome="success")
    assert event.object_id == report


@pytest.mark.req("FR-VER-004")
async def test_what_is_past_the_retention_is_purged_and_nothing_sooner(api_site: ApiSite) -> None:
    workspace_id, people = await team(api_site)
    now = api_site.clock.now()
    old = await an_object(
        api_site, workspace_id, people["ada"], deleted_at=now - timedelta(days=31)
    )
    recent = await an_object(
        api_site, workspace_id, people["ada"], deleted_at=now - timedelta(days=29)
    )
    kept = await an_object(api_site, workspace_id, people["ada"])
    count = await catalogue.purge_expired(
        api_site.database, catalogue.Registry(), api_site.clock, timedelta(days=30)
    )
    assert count == 1
    remaining = {row.id for row in await rows(api_site, tables.object_)}
    assert remaining == {recent, kept}
    assert old not in remaining
    [event] = await rows(api_site, tables.audit_event, event="object.purged")
    assert (event.object_id, event.actor_type) == (old, "system")
