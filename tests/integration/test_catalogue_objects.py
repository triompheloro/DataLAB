# SPDX-License-Identifier: AGPL-3.0-or-later
"""Folders and objects through the API (WP-M1-13 part a; FR-NAV-002, -004, -005; #63)."""

import uuid
from typing import Any

import httpx
import pytest
from datalab_api.catalogue import service as catalogue
from datalab_api.db import tables
from sqlalchemy import insert, select

from .conftest import ApiSite, assert_conforms

pytestmark = pytest.mark.anyio


async def team(site: ApiSite) -> tuple[uuid.UUID, dict[str, uuid.UUID]]:
    """A workspace administered by ada, with bob as editor and carol as viewer; dan outside."""
    people = {name: await site.person(name) for name in ("ada", "bob", "carol", "dan")}
    async with site.database.transaction() as connection:
        workspace_id = uuid.uuid7()
        await connection.execute(insert(tables.workspace).values(id=workspace_id, name="Team"))
        for name, role in (("ada", "administrator"), ("bob", "editor"), ("carol", "viewer")):
            await connection.execute(
                insert(tables.workspace_member).values(
                    workspace_id=workspace_id,
                    principal_id=people[name],
                    principal_type="user",
                    role=role,
                )
            )
    return workspace_id, people


async def an_object(
    site: ApiSite, workspace_id: uuid.UUID, owner: uuid.UUID, folder_id: Any = None, **values: Any
) -> uuid.UUID:
    object_id = uuid.uuid7()
    async with site.database.transaction() as connection:
        await connection.execute(
            insert(tables.object_).values(
                id=object_id,
                workspace_id=workspace_id,
                folder_id=folder_id,
                type=values.pop("type", "dashboard"),
                name=values.pop("name", "Sales"),
                owner_id=owner,
                **values,
            )
        )
    return object_id


async def folder(
    client: httpx.AsyncClient, workspace_id: uuid.UUID, name: str, parent: Any = None
) -> str:
    answer = await client.post(
        "/api/v1/folders",
        json={"workspace_id": str(workspace_id), "parent_id": parent, "name": name},
    )
    assert answer.status_code == 201, answer.text
    return str(answer.json()["id"])


async def events(site: ApiSite, name: str) -> list[Any]:
    async with site.database.transaction() as connection:
        return list(
            (
                await connection.execute(
                    select(tables.audit_event)
                    .where(
                        tables.audit_event.c.event == name,
                        tables.audit_event.c.outcome != "denied",
                    )
                    .order_by(tables.audit_event.c.seq)
                )
            ).all()
        )


@pytest.mark.req("FR-NAV-002")
async def test_folders_are_created_listed_renamed_and_moved(api_site: ApiSite) -> None:
    workspace_id, _ = await team(api_site)
    async with await api_site.session("bob") as bob:
        top = await folder(bob, workspace_id, "Reports")
        inner = await folder(bob, workspace_id, "2026", top)
        assert (
            await bob.post(
                "/api/v1/folders",
                json={"workspace_id": str(workspace_id), "parent_id": top, "name": "2026"},
            )
        ).status_code == 409
        listed = await bob.get("/api/v1/folders", params={"workspace_id": str(workspace_id)})
        assert_conforms(listed, "GET", "/api/v1/folders")
        assert [item["name"] for item in listed.json()["items"]] == ["Reports"]
        children = await bob.get(
            "/api/v1/folders", params={"workspace_id": str(workspace_id), "parent_id": top}
        )
        assert [item["id"] for item in children.json()["items"]] == [inner]
        # An editor does not manage a folder: renaming and moving need `manage`.
        assert (await bob.patch(f"/api/v1/folders/{inner}", json={"name": "x"})).status_code == 403
    async with await api_site.session("ada") as ada:
        read = await ada.get(f"/api/v1/folders/{inner}")
        assert read.json()["link"] == f"/w/{workspace_id}/f/{inner}"
        renamed = await ada.patch(
            f"/api/v1/folders/{inner}",
            json={"name": "Year 2026"},
            headers={"If-Match": read.headers["ETag"]},
        )
        assert renamed.json()["name"] == "Year 2026"
        stale = await ada.patch(
            f"/api/v1/folders/{inner}",
            json={"name": "Again"},
            headers={"If-Match": read.headers["ETag"]},
        )
        assert stale.status_code == 412
        moved = await ada.patch(f"/api/v1/folders/{inner}", json={"parent_id": None})
        assert moved.json()["parent_id"] is None
    assert len(await events(api_site, "object.renamed")) == 1
    [move] = await events(api_site, "object.moved")
    assert move.details == {"previous_folder_id": top}


@pytest.mark.req("FR-NAV-002")
async def test_a_folder_never_goes_into_itself_nor_deeper_than_ten_levels(
    api_site: ApiSite,
) -> None:
    workspace_id, _ = await team(api_site)
    async with await api_site.session("ada") as ada:
        chain = [await folder(ada, workspace_id, "1")]
        for level in range(2, 11):
            chain.append(await folder(ada, workspace_id, str(level), chain[-1]))
        too_deep = await ada.post(
            "/api/v1/folders",
            json={"workspace_id": str(workspace_id), "parent_id": chain[-1], "name": "11"},
        )
        assert too_deep.status_code == 409
        # A shallow tree, so that only the rule on cycles applies.
        parent = await folder(ada, workspace_id, "parent")
        child = await folder(ada, workspace_id, "child", parent)
        into_itself = await ada.patch(f"/api/v1/folders/{parent}", json={"parent_id": parent})
        into_child = await ada.patch(f"/api/v1/folders/{parent}", json={"parent_id": child})
        assert (into_itself.status_code, into_child.status_code) == (409, 409)
        # A subtree of two levels fits under level 8, not under level 9.
        other = await folder(ada, workspace_id, "other")
        await folder(ada, workspace_id, "child", other)
        fits = await ada.patch(f"/api/v1/folders/{other}", json={"parent_id": chain[7]})
        assert fits.status_code == 200
        beyond = await ada.patch(f"/api/v1/folders/{other}", json={"parent_id": chain[8]})
        assert beyond.status_code == 409


@pytest.mark.req("FR-WS-032")
async def test_moving_a_folder_moves_its_content_and_what_it_inherits(api_site: ApiSite) -> None:
    workspace_id, people = await team(api_site)
    async with await api_site.session("ada") as ada:
        private = await folder(ada, workspace_id, "Private")
        shared = await folder(ada, workspace_id, "Shared")
        inside = await folder(ada, workspace_id, "Inside", private)
    report = await an_object(api_site, workspace_id, people["ada"], uuid.UUID(inside))
    async with api_site.database.transaction() as connection:
        await connection.execute(
            insert(tables.permission).values(
                id=uuid.uuid7(),
                workspace_id=workspace_id,
                target_id=uuid.UUID(shared),
                target_type="folder",
                principal_id=people["dan"],
                principal_type="user",
                level="view",
            )
        )
    async with await api_site.session("dan") as dan:
        assert (await dan.get(f"/api/v1/objects/{report}")).status_code == 404
    async with await api_site.session("ada") as ada:
        assert (
            await ada.patch(f"/api/v1/folders/{inside}", json={"parent_id": shared})
        ).status_code == 200
    async with await api_site.session("dan") as dan:
        seen = await dan.get(f"/api/v1/objects/{report}")
        assert seen.status_code == 200
        assert seen.json()["my_permission"] == "view"


@pytest.mark.req("FR-NAV-002")
async def test_only_an_empty_folder_is_deleted(api_site: ApiSite) -> None:
    workspace_id, people = await team(api_site)
    async with await api_site.session("ada") as ada:
        top = await folder(ada, workspace_id, "Top")
        report = await an_object(api_site, workspace_id, people["ada"], uuid.UUID(top))
        assert (await ada.delete(f"/api/v1/folders/{top}")).status_code == 409
        assert (await ada.delete(f"/api/v1/objects/{report}")).status_code == 204
        assert (await ada.delete(f"/api/v1/folders/{top}")).status_code == 204
        assert (await ada.get(f"/api/v1/folders/{top}")).status_code == 404
    async with api_site.database.transaction() as connection:
        binned = (
            await connection.execute(select(tables.object_).where(tables.object_.c.id == report))
        ).one()
    # In the recycle bin, it now belongs to the root (#63, decision 4).
    assert (binned.folder_id, binned.deleted_at is not None) == (None, True)


@pytest.mark.req("FR-NAV-004")
async def test_the_envelope_carries_name_description_tags_and_owner(api_site: ApiSite) -> None:
    workspace_id, people = await team(api_site)
    report = await an_object(
        api_site, workspace_id, people["ada"], description="Q3", tags=["sales"]
    )
    async with await api_site.session("carol") as carol:
        answer = await carol.get(f"/api/v1/objects/{report}")
    assert_conforms(answer, "GET", "/api/v1/objects/{object_id}")
    found = answer.json()
    assert (found["name"], found["description"], found["tags"]) == ("Sales", "Q3", ["sales"])
    assert found["owner_id"] == str(people["ada"])
    assert found["my_permission"] == "view"
    assert answer.headers["ETag"] == found["etag"] == 'W/"1"'


@pytest.mark.req("FR-NAV-004")
async def test_objects_are_listed_by_workspace_folder_type_tag_and_owner(api_site: ApiSite) -> None:
    workspace_id, people = await team(api_site)
    async with await api_site.session("ada") as ada:
        top = await folder(ada, workspace_id, "Top")
    first = await an_object(api_site, workspace_id, people["ada"], tags=["sales"])
    second = await an_object(api_site, workspace_id, people["bob"], uuid.UUID(top), type="notebook")

    async def ids(client: httpx.AsyncClient, **params: str) -> list[str]:
        answer = await client.get("/api/v1/objects", params=params)
        return [item["id"] for item in answer.json()["items"]]

    async with await api_site.session("carol") as carol:
        everything = str(workspace_id)
        assert await ids(carol, workspace_id=everything) == [str(first), str(second)]
        assert await ids(carol, workspace_id=everything, folder_id="root") == [str(first)]
        assert await ids(carol, folder_id=top) == [str(second)]
        assert await ids(carol, type="notebook,sheet") == [str(second)]
        assert await ids(carol, tag="sales") == [str(first)]
        assert await ids(carol, owner_id=str(people["bob"])) == [str(second)]
    async with await api_site.session("dan") as dan:
        # Nothing of a workspace one does not belong to, and no sign that it exists.
        assert await ids(dan, workspace_id=everything) == []


@pytest.mark.req("FR-NAV-005")
async def test_an_objects_link_keeps_working_after_rename_and_move(api_site: ApiSite) -> None:
    workspace_id, people = await team(api_site)
    report = await an_object(api_site, workspace_id, people["ada"])
    async with await api_site.session("ada") as ada:
        top = await folder(ada, workspace_id, "Top")
        before = (await ada.get(f"/api/v1/objects/{report}")).json()["link"]
        assert before == f"/w/{workspace_id}/dashboards/{report}"
        changed = await ada.patch(
            f"/api/v1/objects/{report}", json={"name": "Renamed", "folder_id": top}
        )
        assert changed.status_code == 200
        after = changed.json()
    assert (after["link"], after["folder_id"], after["etag"]) == (before, top, 'W/"2"')
    [moved] = await events(api_site, "object.moved")
    assert moved.details == {"folder_id": top}


@pytest.mark.req("FR-NAV-004")
async def test_an_editor_describes_but_only_a_manager_moves_or_gives_away(
    api_site: ApiSite,
) -> None:
    workspace_id, people = await team(api_site)
    report = await an_object(api_site, workspace_id, people["ada"])
    path = f"/api/v1/objects/{report}"
    async with await api_site.session("bob") as bob:
        described = await bob.patch(path, json={"description": "New", "tags": ["a", "b"]})
        assert described.json()["tags"] == ["a", "b"]
        assert (await bob.patch(path, json={"folder_id": None})).status_code == 403
        assert (await bob.patch(path, json={"owner_id": str(people["bob"])})).status_code == 403
        assert (await bob.delete(path)).status_code == 403
    async with await api_site.session("carol") as carol:
        assert (await carol.patch(path, json={"name": "x"})).status_code == 403
    async with await api_site.session("ada") as ada:
        assert (await ada.patch(path, json={"owner_id": str(people["dan"])})).status_code == 409
        given = await ada.patch(path, json={"owner_id": str(people["bob"])})
        assert given.json()["owner_id"] == str(people["bob"])
        assert (await ada.patch(path, json={"restricted": True})).status_code == 400
    [details] = await events(api_site, "object.details_changed")
    assert details.details == {"fields": ["description", "tags"]}
    [owner] = await events(api_site, "object.owner_changed")
    assert owner.details == {
        "previous_owner_id": str(people["ada"]),
        "owner_id": str(people["bob"]),
    }


@pytest.mark.req("FR-NAV-001")
async def test_opening_an_object_is_recorded_once_a_day(api_site: ApiSite) -> None:
    workspace_id, people = await team(api_site)
    report = await an_object(api_site, workspace_id, people["ada"])
    async with await api_site.session("carol") as carol:
        for _ in range(3):
            await carol.get(f"/api/v1/objects/{report}")
    api_site.clock.advance(24 * 3600)
    async with await api_site.session("carol") as carol:
        await carol.get(f"/api/v1/objects/{report}")
    opened = await events(api_site, "object.opened")
    assert len(opened) == 2
    assert opened[0].details["day"] != opened[1].details["day"]


@pytest.mark.req("FR-NAV-004")
async def test_a_type_with_a_duplicate_is_copied_and_others_are_refused(api_site: ApiSite) -> None:
    workspace_id, people = await team(api_site)
    report = await an_object(api_site, workspace_id, people["ada"], tags=["x"])
    copied: list[tuple[uuid.UUID, uuid.UUID]] = []

    async def duplicate(connection: Any, source: uuid.UUID, copy: uuid.UUID) -> None:
        copied.append((source, copy))

    async with await api_site.session("bob") as bob:
        path = f"/api/v1/objects/{report}/duplicate"
        assert (await bob.post(path, json={})).status_code == 409
        types = catalogue.Registry()
        types.register("dashboard", catalogue.TypeBehaviour(duplicate=duplicate))
        app: Any = api_site.transport.app
        app.state.object_types = types
        answer = await bob.post(path, json={})
        assert answer.status_code == 201
    copy = answer.json()
    assert (copy["owner_id"], copy["tags"], copy["name"]) == (str(people["bob"]), ["x"], "Sales")
    assert copied == [(report, uuid.UUID(copy["id"]))]
    async with await api_site.session("carol") as carol:
        # A viewer may view the source, but not put anything in the workspace.
        assert (await carol.post(path, json={})).status_code == 403


def test_the_registry_knows_only_the_catalogue_types_once() -> None:
    types = catalogue.Registry()
    types.register("sheet", catalogue.TypeBehaviour())
    with pytest.raises(ValueError, match="already"):
        types.register("sheet", catalogue.TypeBehaviour())
    with pytest.raises(ValueError, match="unknown"):
        types.register("spreadsheet", catalogue.TypeBehaviour())
    assert types.behaviour("notebook") == catalogue.TypeBehaviour()
