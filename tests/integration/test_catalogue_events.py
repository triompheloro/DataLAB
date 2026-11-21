# SPDX-License-Identifier: AGPL-3.0-or-later
"""The catalogue's server events (WP-M1-27; realtime.md, "Delivery (#86)", "The check follows
the place of the change").

What a change publishes is read back from the Valkey stand-in and offered to tabs of different
users and watched identifiers, through the same check the stream makes when it sends an event.
"""

import asyncio
import uuid
from typing import Any

import pytest
from datalab_api.db import tables
from datalab_api.events import service as events
from datalab_common.events import STREAM, Event, decode
from sqlalchemy import insert

from .conftest import ApiSite
from .test_catalogue_objects import an_object, folder, team
from .test_events import opened  # noqa: F401  # the fixture of an open stream

pytestmark = pytest.mark.anyio


def published(site: ApiSite) -> list[Event]:
    return [
        event for _id, fields in site.valkey.streams.get(STREAM, []) if (event := decode(fields))
    ]


async def heard(site: ApiSite, name: str, *watched: Any) -> list[tuple[str, dict[str, Any]]]:
    """What a tab of `name` watching `watched` receives of everything published so far."""
    tab = events.Tab(
        site.users[name], uuid.uuid7(), frozenset(uuid.UUID(str(item)) for item in watched)
    )
    return [
        (event.type, dict(event.data))
        for event in published(site)
        if await events.admits(site.database.runtime(), tab, event)
    ]


def change(item: Any, kind: str) -> tuple[str, dict[str, Any]]:
    return ("object.changed", {"object_id": str(item), "change": kind})


@pytest.mark.req("FR-NAV-002")
async def test_watchers_of_a_folder_hear_renames_moves_and_deletions(api_site: ApiSite) -> None:
    workspace_id, people = await team(api_site)
    async with await api_site.session("ada") as ada:
        top = await folder(ada, workspace_id, "Top")
        report = await an_object(api_site, workspace_id, people["ada"], uuid.UUID(top))
        assert (
            await ada.patch(f"/api/v1/objects/{report}", json={"name": "New"})
        ).status_code == 200
        assert (
            await ada.patch(f"/api/v1/objects/{report}", json={"folder_id": None})
        ).status_code == 200
    # carol, a viewer, watching the folder: the rename and the move away from it.
    assert await heard(api_site, "carol", top) == [
        change(report, "renamed"),
        change(report, "moved"),
    ]
    # Watching the workspace (its root): only the move into the root.
    assert await heard(api_site, "carol", workspace_id) == [change(report, "moved")]
    # dan is not a member: nothing, whatever he watches.
    assert await heard(api_site, "dan", top, workspace_id, report) == []
    api_site.valkey.streams.clear()
    async with await api_site.session("ada") as ada:
        assert (await ada.delete(f"/api/v1/objects/{report}")).status_code == 204
    assert await heard(api_site, "carol", workspace_id) == [change(report, "deleted")]
    assert await heard(api_site, "dan", workspace_id, report) == []


@pytest.mark.req("FR-VER-004")
async def test_watchers_hear_a_restoration(api_site: ApiSite) -> None:
    workspace_id, people = await team(api_site)
    report = await an_object(api_site, workspace_id, people["ada"])
    async with await api_site.session("ada") as ada:
        assert (await ada.delete(f"/api/v1/objects/{report}")).status_code == 204
        api_site.valkey.streams.clear()
        assert (await ada.post(f"/api/v1/objects/{report}/restore")).status_code == 200
    assert await heard(api_site, "carol", workspace_id) == [change(report, "restored")]
    assert await heard(api_site, "dan", workspace_id) == []


@pytest.mark.req("FR-NAV-002")
async def test_watchers_hear_folders_change_where_they_are(api_site: ApiSite) -> None:
    workspace_id, _people = await team(api_site)
    async with await api_site.session("ada") as ada:
        top = await folder(ada, workspace_id, "Top")
        other = await folder(ada, workspace_id, "Other")
        api_site.valkey.streams.clear()
        assert (await ada.patch(f"/api/v1/folders/{top}", json={"name": "New"})).status_code == 200
        moving = await ada.patch(f"/api/v1/folders/{top}", json={"parent_id": other})
        assert moving.status_code == 200
        # The root's watchers: the rename, and the move out of the root.
        root = [change(top, "renamed"), change(top, "moved")]
        assert await heard(api_site, "carol", workspace_id) == root
        # The new parent's watchers: the move in.
        assert await heard(api_site, "carol", other) == [change(top, "moved")]
        api_site.valkey.streams.clear()
        assert (await ada.delete(f"/api/v1/folders/{top}")).status_code == 204
    # Checked when sent: the deletion where it was, to the watchers of that place.
    assert await heard(api_site, "carol", other) == [change(top, "deleted")]
    assert await heard(api_site, "carol", workspace_id) == []


@pytest.mark.req("FR-NAV-002")
async def test_a_refused_or_rolled_back_change_publishes_nothing(api_site: ApiSite) -> None:
    workspace_id, people = await team(api_site)
    report = await an_object(api_site, workspace_id, people["ada"])
    async with await api_site.session("ada") as ada:
        top = await folder(ada, workspace_id, "Top")
        inner = await folder(ada, workspace_id, "Inner", top)
        api_site.valkey.streams.clear()
        # Into its own subfolder: refused once the change was under way.
        assert (
            await ada.patch(f"/api/v1/folders/{top}", json={"parent_id": inner})
        ).status_code == 409
    async with await api_site.session("carol") as carol:
        assert (
            await carol.patch(f"/api/v1/objects/{report}", json={"name": "x"})
        ).status_code == 403
        assert (await carol.delete(f"/api/v1/objects/{report}")).status_code == 403
    assert published(api_site) == []


def grant(principal: uuid.UUID, level: str, kind: str = "user") -> dict[str, str]:
    return {"principal_id": str(principal), "principal_type": kind, "level": level}


@pytest.mark.req("FR-NAV-002")
async def test_a_grant_change_tells_the_affected_users_only(api_site: ApiSite) -> None:
    workspace_id, people = await team(api_site)
    report = await an_object(api_site, workspace_id, people["ada"])
    group_id = uuid.uuid7()
    async with api_site.database.transaction() as connection:
        await connection.execute(insert(tables.group).values(id=group_id, name="g", origin="local"))
        await connection.execute(
            insert(tables.group_member).values(group_id=group_id, user_id=people["bob"])
        )
        await connection.execute(
            insert(tables.workspace_member).values(
                workspace_id=workspace_id,
                principal_id=group_id,
                principal_type="group",
                role="viewer",
            )
        )
    path = f"/api/v1/objects/{report}/permissions"
    async with await api_site.session("ada") as ada:
        given = [grant(people["carol"], "edit"), grant(group_id, "view", "group")]
        assert (await ada.put(path, json={"items": given})).status_code == 200
        api_site.valkey.streams.clear()
        # The same grants again: nobody's access changes, nothing is said.
        assert (await ada.put(path, json={"items": given})).status_code == 200
        assert published(api_site) == []
        assert (await ada.put(path, json={"items": given[1:]})).status_code == 200
    told = ("permission.changed", {"object_id": str(report)})
    assert await heard(api_site, "carol") == [told]
    assert await heard(api_site, "bob") == []
    assert await heard(api_site, "ada") == []


@pytest.mark.req("FR-NAV-002")
async def test_a_membership_change_tells_the_member(api_site: ApiSite) -> None:
    workspace_id, people = await team(api_site)
    path = f"/api/v1/workspaces/{workspace_id}/members/{people['dan']}"
    told = ("permission.changed", {"object_id": str(workspace_id)})
    async with await api_site.session("ada") as ada:
        assert (
            await ada.put(path, json={"principal_type": "user", "role": "viewer"})
        ).status_code == 200
        assert await heard(api_site, "dan") == [told]
        assert await heard(api_site, "carol") == []
        api_site.valkey.streams.clear()
        assert (await ada.delete(path)).status_code == 204
    assert await heard(api_site, "dan") == [told]


@pytest.mark.req("FR-NAV-002")
async def test_an_open_tab_hears_another_users_rename_within_two_seconds(
    api_site: ApiSite,
    opened: Any,  # noqa: F811  # the fixture imported above
) -> None:
    workspace_id, people = await team(api_site)
    report = await an_object(api_site, workspace_id, people["ada"])
    carol = await opened("carol", workspace_id)
    async with await api_site.session("bob") as bob:
        assert (
            await bob.patch(f"/api/v1/objects/{report}", json={"name": "Live"})
        ).status_code == 200
    async with asyncio.timeout(2):
        (received,) = await carol.until(1)
    assert (received.event, received.data) == change(report, "renamed")
