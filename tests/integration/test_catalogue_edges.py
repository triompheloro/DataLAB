# SPDX-License-Identifier: AGPL-3.0-or-later
"""Edges of the catalogue (WP-M1-13): pages, refusals and what only a race reaches."""

import asyncio
import base64
import uuid
from datetime import timedelta
from typing import Any

import pytest
from datalab_api.audit.schemas import Auth
from datalab_api.authz import service as authz
from datalab_api.catalogue import bin as recycle_bin
from datalab_api.catalogue import folders, grants, objects
from datalab_api.catalogue import service as catalogue
from datalab_api.catalogue.workspaces import UnknownError
from datalab_api.db import tables
from sqlalchemy import insert, select

from .conftest import ApiSite
from .test_catalogue_grants import grant
from .test_catalogue_objects import an_object, folder, team
from .test_search import indexed

pytestmark = pytest.mark.anyio


async def pages(client: Any, path: str, **params: str) -> list[list[str]]:
    """Every page of a listing, two items at a time."""
    found: list[list[str]] = []
    cursor: str | None = None
    while True:
        query = {"limit": "2", **params, **({"cursor": cursor} if cursor else {})}
        answer = (await client.get(path, params=query)).json()
        found.append([item["id"] for item in answer["items"]])
        cursor = answer.get("next_cursor")
        if cursor is None:
            return found


@pytest.mark.req("FR-NAV-002")
async def test_listings_of_folders_objects_and_the_bin_go_page_by_page(api_site: ApiSite) -> None:
    workspace_id, people = await team(api_site)
    for _ in range(3):
        await an_object(api_site, workspace_id, people["ada"])
        await an_object(api_site, workspace_id, people["ada"], deleted_at=api_site.clock.now())
    async with await api_site.session("ada") as ada:
        for number in range(3):
            await folder(ada, workspace_id, f"F{number}")
        workspace = {"workspace_id": str(workspace_id)}
        for path, params in (
            ("/api/v1/folders", workspace),
            ("/api/v1/objects", workspace),
            (f"/api/v1/workspaces/{workspace_id}/recycle-bin", {}),
        ):
            found = await pages(ada, path, **params)
            assert [len(page) for page in found] == [2, 1], path
            assert len(set(found[0] + found[1])) == 3


@pytest.mark.req("FR-NAV-003")
async def test_a_search_cursor_out_of_range_is_refused(api_site: ApiSite) -> None:
    await team(api_site)
    async with await api_site.session("carol") as carol:
        for position in ("0", "10001"):
            cursor = base64.urlsafe_b64encode(position.encode()).decode().rstrip("=")
            answer = await carol.get("/api/v1/search", params={"q": "x", "cursor": cursor})
            assert answer.status_code == 400


@pytest.mark.req("FR-WS-032")
async def test_replacing_grants_keeps_the_same_and_changes_a_level(api_site: ApiSite) -> None:
    workspace_id, people = await team(api_site)
    report = await an_object(api_site, workspace_id, people["ada"])
    path = f"/api/v1/objects/{report}/permissions"
    async with await api_site.session("ada") as ada:
        await ada.put(path, json={"items": [grant(people["carol"], "view")]})
        same = await ada.put(path, json={"items": [grant(people["carol"], "view")]})
        raised = await ada.put(path, json={"items": [grant(people["carol"], "edit")]})
    assert same.json()["items"] == [grant(people["carol"], "view")]
    assert raised.json()["items"] == [grant(people["carol"], "edit")]
    async with api_site.database.transaction() as connection:
        changes = (
            await connection.execute(
                select(tables.audit_event.c.event, tables.audit_event.c.details["level"])
                .where(tables.audit_event.c.event.like("permission.%"))
                .order_by(tables.audit_event.c.seq)
            )
        ).all()
    # Unchanged, nothing recorded; a new level is recorded as granted at that level.
    assert [(event, level) for event, level in changes] == [
        ("permission.granted", "view"),
        ("permission.granted", "edit"),
    ]


@pytest.mark.req("FR-WS-032")
async def test_a_token_bound_to_another_workspace_cannot_create_there(api_site: ApiSite) -> None:
    workspace_id, _ = await team(api_site)
    other = uuid.uuid7()
    async with api_site.database.transaction() as connection:
        await connection.execute(insert(tables.workspace).values(id=other, name="Other"))
    async with await api_site.token("ada", ["write"], workspace_id=other) as script:
        answer = await script.post(
            "/api/v1/folders", json={"workspace_id": str(workspace_id), "name": "x"}
        )
    assert answer.status_code == 404


async def a_context(site: ApiSite, name: str, scopes: frozenset[str]) -> authz.SecurityContext:
    async with site.database.transaction() as connection:
        found = await authz.context_for(
            connection, user_id=site.users[name], auth=Auth.session(), token_scopes=scopes
        )
    assert found is not None
    return found


@pytest.mark.req("FR-WS-032")
async def test_a_read_token_reaches_no_folder_to_change(api_site: ApiSite) -> None:
    await team(api_site)
    who = await a_context(api_site, "ada", frozenset({"read"}))
    async with api_site.database.transaction() as connection:
        await authz.scope(connection, who)
        editable = (
            await connection.execute(
                select(tables.folder.c.id).where(authz.visible_folders(who, "edit"))
            )
        ).all()
    assert editable == []


@pytest.mark.req("FR-NAV-002")
async def test_a_target_gone_after_its_check_is_unknown(api_site: ApiSite) -> None:
    """A row deleted between the access check and its lock: the answer is 404, not 500."""
    await team(api_site)
    missing = uuid.uuid7()
    async with api_site.database.transaction() as connection:
        with pytest.raises(UnknownError):
            await folders._locked(connection, missing)
        with pytest.raises(UnknownError):
            await objects._locked(connection, missing)
        with pytest.raises(UnknownError):
            await grants._target(connection, "folder", missing, lock=True)


@pytest.mark.req("FR-NAV-004")
async def test_only_a_known_type_of_object_is_created(api_site: ApiSite) -> None:
    workspace_id, _ = await team(api_site)
    who = await a_context(api_site, "ada", frozenset({"read", "write"}))
    async with api_site.database.transaction() as connection:
        with pytest.raises(ValueError, match="unknown object type"):
            await objects.create_object(
                connection,
                who,
                workspace_id=workspace_id,
                folder_id=None,
                object_type="spreadsheet-of-doom",
                name="x",
                clock=api_site.clock,
                address=None,
            )


@pytest.mark.req("FR-VER-004")
async def test_the_periodic_purge_survives_a_failed_round(
    api_site: ApiSite, monkeypatch: pytest.MonkeyPatch
) -> None:
    rounds: list[str] = []

    async def purge_expired(*_: Any) -> int:
        rounds.append("purge")
        if len(rounds) == 1:
            raise RuntimeError("the database went away")
        return 0

    async def sleep(seconds: float) -> None:
        assert seconds == timedelta(hours=1).total_seconds()
        if len(rounds) == 2:
            raise asyncio.CancelledError

    monkeypatch.setattr(recycle_bin, "purge_expired", purge_expired)
    monkeypatch.setattr(asyncio, "sleep", sleep)
    with pytest.raises(asyncio.CancelledError):
        await catalogue.purge_periodically(
            api_site.database, catalogue.Registry(), api_site.clock, timedelta(days=30)
        )
    assert rounds == ["purge", "purge"]


@pytest.mark.req("FR-NAV-004")
async def test_listings_give_a_token_the_same_level_as_a_read_of_the_object(
    api_site: ApiSite,
) -> None:
    workspace_id, people = await team(api_site)
    report = await indexed(api_site, workspace_id, people["ada"], "Revenue")
    async with await api_site.session("ada") as ada:
        await ada.get(f"/api/v1/objects/{report}")
        await ada.put(f"/api/v1/me/favourites/{report}")
    async with await api_site.token("ada", ["read"]) as script:
        read = (await script.get(f"/api/v1/objects/{report}")).json()["my_permission"]
        listed = [
            (await script.get(path, params=params)).json()["items"][0]["my_permission"]
            for path, params in (
                ("/api/v1/objects", {"workspace_id": str(workspace_id)}),
                ("/api/v1/search", {"q": "reven"}),
                ("/api/v1/me/recent", {}),
                ("/api/v1/me/favourites", {}),
            )
        ]
    assert read == "manage"
    assert listed == ["manage"] * 4


@pytest.mark.req("FR-NAV-002")
async def test_a_folder_of_another_workspace_is_no_place_for_a_new_folder(
    api_site: ApiSite,
) -> None:
    workspace_id, people = await team(api_site)
    other = uuid.uuid7()
    async with api_site.database.transaction() as connection:
        await connection.execute(insert(tables.workspace).values(id=other, name="Other"))
        await connection.execute(
            insert(tables.workspace_member).values(
                workspace_id=other,
                principal_id=people["ada"],
                principal_type="user",
                role="administrator",
            )
        )
    async with await api_site.session("ada") as ada:
        elsewhere = await folder(ada, other, "Elsewhere")
        answer = await ada.post(
            "/api/v1/folders",
            json={"workspace_id": str(workspace_id), "parent_id": elsewhere, "name": "x"},
        )
    assert answer.status_code == 404


@pytest.mark.req("FR-WS-032")
async def test_a_bound_token_has_no_level_on_another_workspace(api_site: ApiSite) -> None:
    workspace_id, _ = await team(api_site)
    async with api_site.database.transaction() as connection:
        who = await authz.context_for(
            connection,
            user_id=api_site.users["ada"],
            auth=Auth.session(),
            token_scopes=frozenset({"read"}),
            token_workspace_id=uuid.uuid7(),
        )
        assert who is not None
        assert await authz.level_of(connection, who, authz.Target.workspace(workspace_id)) is None
