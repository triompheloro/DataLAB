# SPDX-License-Identifier: AGPL-3.0-or-later
"""Versions and publication through the API (WP-M1-40; #172, decision 1; FR-VER-001 to -003,
FR-COLLAB-010). The sync service's side, which cuts the automatic versions, is tested in
crates/dl-sync; here its rows are written as its role would."""

import asyncio
import json
import uuid
from collections.abc import Callable, Iterator
from typing import Any

import datalab_core
import pytest
from datalab_api.audit import service as audit
from datalab_api.audit.schemas import Actor, Auth, Entry
from datalab_api.db import tables
from datalab_api.documents import hooks, versions
from datalab_common.errors import FieldProblem
from datalab_common.events import STREAM, decode
from sqlalchemy import delete, func, insert, select, text, update

from .conftest import ApiSite
from .test_catalogue_objects import events, team
from .test_documents import a_document

pytestmark = pytest.mark.anyio

# A client id for each edit: the core refuses one that already wrote to the state.
CLIENTS = iter(range(100, 10_000))


async def state_of(site: ApiSite, document_id: uuid.UUID) -> tuple[bytes, int]:
    """The draft as the sync service stores it: the state, and the last update's number."""
    async with site.database.transaction() as connection:
        found = (
            await connection.execute(
                select(tables.document).where(tables.document.c.id == document_id)
            )
        ).one()
        rows = (
            await connection.execute(
                select(tables.doc_update.c.seq, tables.doc_update.c.update)
                .where(tables.doc_update.c.document_id == document_id)
                .order_by(tables.doc_update.c.seq)
            )
        ).all()
    parts = [bytes(found.snapshot), *(bytes(row.update) for row in rows)]
    return datalab_core.merge_updates(parts), (rows[-1].seq if rows else found.snapshot_seq)


async def edit(
    site: ApiSite,
    document_id: uuid.UUID,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
    change: Callable[[dict[str, Any]], None],
) -> int:
    """What an editor and the sync service do: one update that applies `change` to the content,
    stored with its author. Returns its number."""
    state, _ = await state_of(site, document_id)
    content = json.loads(datalab_core.materialise("scratch", state, []))
    change(content["content"])
    update_bytes = datalab_core.replace(
        "scratch", state, json.dumps(content).encode(), next(CLIENTS)
    )
    async with site.database.sync().transaction() as connection:
        seq: int = (
            await connection.execute(
                insert(tables.doc_update)
                .values(
                    document_id=document_id,
                    workspace_id=workspace_id,
                    update=update_bytes,
                    user_id=user_id,
                    at=site.clock.now(),
                )
                .returning(tables.doc_update.c.seq)
            )
        ).scalar_one()
    return seq


def title(words: str) -> Callable[[dict[str, Any]], None]:
    def change(content: dict[str, Any]) -> None:
        content["title"] = words

    return change


def item(identifier: str, words: str) -> Callable[[dict[str, Any]], None]:
    def change(content: dict[str, Any]) -> None:
        content["items"].append({"id": identifier, "text": words, "props": {}})

    return change


async def compact(site: ApiSite, document_id: uuid.UUID) -> None:
    """What the sync service does after it has cut a version: fold the updates into the snapshot."""
    state, last = await state_of(site, document_id)
    async with site.database.sync().transaction() as connection:
        await connection.execute(
            update(tables.document)
            .where(tables.document.c.id == document_id)
            .values(snapshot=state, snapshot_seq=last)
        )
        await connection.execute(
            delete(tables.doc_update).where(tables.doc_update.c.document_id == document_id)
        )


async def stored_versions(site: ApiSite, document_id: uuid.UUID) -> list[Any]:
    async with site.database.transaction() as connection:
        return list(
            (
                await connection.execute(
                    select(tables.doc_version)
                    .where(tables.doc_version.c.document_id == document_id)
                    .order_by(tables.doc_version.c.number)
                )
            ).all()
        )


async def cut(
    site: ApiSite, document_id: uuid.UUID, workspace_id: uuid.UUID, **values: Any
) -> None:
    """A version as the sync service writes it: the state, with the authors since the last one."""
    state, last = await state_of(site, document_id)
    previous = await stored_versions(site, document_id)
    async with site.database.sync().transaction() as connection:
        authors = (
            (
                await connection.execute(
                    select(tables.doc_update.c.user_id)
                    .where(
                        tables.doc_update.c.document_id == document_id,
                        tables.doc_update.c.seq > (previous[-1].covered_seq if previous else 0),
                    )
                    .distinct()
                )
            )
            .scalars()
            .all()
        )
        await connection.execute(
            insert(tables.doc_version).values(
                id=uuid.uuid7(),
                document_id=document_id,
                workspace_id=workspace_id,
                number=len(previous) + 1,
                state=state,
                materialised=datalab_core.materialise("scratch", state, []),
                covered_seq=last,
                authors=sorted(authors),
                kind="automatic",
                at=site.clock.now(),
            )
        )


def path_of(document_id: uuid.UUID, tail: str) -> str:
    return f"/api/v1/documents/{document_id}/{tail}"


# --- Criterion 1: the history -------------------------------------------------------------


@pytest.mark.req("FR-VER-001")
async def test_the_history_lists_versions_with_their_authors_newest_first(
    api_site: ApiSite,
) -> None:
    workspace_id, people = await team(api_site)
    document_id = await a_document(api_site, workspace_id, people["ada"])
    await edit(api_site, document_id, workspace_id, people["bob"], title("One"))
    await edit(api_site, document_id, workspace_id, people["ada"], item("i_aaaaaa", "a"))
    await cut(api_site, document_id, workspace_id)
    api_site.clock.advance(seconds=600)
    await edit(api_site, document_id, workspace_id, people["ada"], title("Two"))
    await compact(api_site, document_id)  # the rows that carry the users are gone
    await cut(api_site, document_id, workspace_id)
    async with await api_site.session("bob") as bob:
        answer = await bob.get(path_of(document_id, "versions"))
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["published_number"] is None
    assert "next_cursor" not in body
    first, second = body["items"][1], body["items"][0]
    assert (second["number"], first["number"]) == (2, 1)
    assert (first["kind"], first["name"], first["is_published"]) == ("automatic", None, False)
    assert sorted(first["authors"]) == sorted([str(people["bob"]), str(people["ada"])])
    assert second["at"] > first["at"]
    assert set(first) == {"number", "kind", "name", "is_published", "authors", "at"}


@pytest.mark.req("FR-VER-001")
async def test_the_history_is_paged_and_needs_edit(api_site: ApiSite) -> None:
    workspace_id, people = await team(api_site)
    document_id = await a_document(api_site, workspace_id, people["ada"])
    for words in ("a", "b", "c"):
        await edit(api_site, document_id, workspace_id, people["bob"], title(words))
        await cut(api_site, document_id, workspace_id)
    async with await api_site.session("bob") as bob:
        page = (await bob.get(path_of(document_id, "versions"), params={"limit": 2})).json()
        assert [entry["number"] for entry in page["items"]] == [3, 2]
        rest = (
            await bob.get(
                path_of(document_id, "versions"),
                params={"limit": 2, "cursor": page["next_cursor"]},
            )
        ).json()
        assert [entry["number"] for entry in rest["items"]] == [1]
        assert "next_cursor" not in rest
        assert (
            await bob.get(path_of(document_id, "versions"), params={"cursor": "x"})
        ).status_code == 400
        assert (await bob.get(path_of(uuid.uuid7(), "versions"))).status_code == 404
    async with await api_site.session("carol") as carol:
        assert (await carol.get(path_of(document_id, "versions"))).status_code == 403
    async with await api_site.session("dan") as dan:
        assert (await dan.get(path_of(document_id, "versions"))).status_code == 404


@pytest.mark.req("FR-VER-001")
async def test_naming_a_version_records_the_draft_as_it_is_and_audits_it(
    api_site: ApiSite,
) -> None:
    workspace_id, people = await team(api_site)
    document_id = await a_document(api_site, workspace_id, people["ada"])
    last = await edit(api_site, document_id, workspace_id, people["bob"], title("Plan"))
    async with await api_site.session("ada") as ada:
        named = await ada.post(path_of(document_id, "versions"), json={"name": "Before review"})
        assert named.status_code == 201, named.text
        body = named.json()
        assert (body["number"], body["kind"], body["name"]) == (1, "named", "Before review")
        assert body["authors"] == [str(people["bob"])]
        assert body["is_published"] is False
        # Later edits do not change it.
        await edit(api_site, document_id, workspace_id, people["ada"], title("Other"))
        second = await ada.post(path_of(document_id, "versions"), json={"name": "Second"})
        assert second.json()["number"] == 2
        assert second.json()["authors"] == [str(people["ada"])]
        content = await ada.get(path_of(document_id, "content"), params={"version": "1"})
    assert content.json()["content"]["title"] == "Plan"
    (first, _) = await stored_versions(api_site, document_id)
    assert first.covered_seq == last
    assert json.loads(first.materialised)["content"]["title"] == "Plan"
    named_events = await events(api_site, "object.details_changed")
    assert [event.details for event in named_events] == [{"fields": ["version_name"]}] * 2
    assert named_events[0].object_id == document_id
    assert named_events[0].actor_id == people["ada"]
    assert named_events[0].object_type == "sheet"
    # Never the name itself.
    assert "Before review" not in json.dumps([event.details for event in named_events])


@pytest.mark.req("FR-VER-001", "FR-WS-030")
async def test_naming_a_version_is_for_editors_and_wrong_names_are_refused(
    api_site: ApiSite,
) -> None:
    workspace_id, people = await team(api_site)
    document_id = await a_document(api_site, workspace_id, people["ada"])
    path = path_of(document_id, "versions")
    async with await api_site.session("carol") as carol:
        assert (await carol.post(path, json={"name": "x"})).status_code == 403
    async with await api_site.session("dan") as dan:
        assert (await dan.post(path, json={"name": "x"})).status_code == 404
    async with await api_site.session("bob") as bob:
        for wrong in ({}, {"name": ""}, {"name": "x" * 201}, {"name": "x", "extra": 1}):
            assert (await bob.post(path, json=wrong)).status_code == 400, wrong
        assert (
            await bob.post(path_of(uuid.uuid7(), "versions"), json={"name": "x"})
        ).status_code == 404
    assert await stored_versions(api_site, document_id) == []
    async with api_site.database.transaction() as connection:
        denied = (
            await connection.execute(
                select(func.count()).where(
                    tables.audit_event.c.event == "object.details_changed",
                    tables.audit_event.c.outcome == "denied",
                )
            )
        ).scalar_one()
    assert denied == 3  # carol, dan, and bob on a document that does not exist


# --- Criterion 2: viewers read the published content --------------------------------------


@pytest.mark.req("FR-VER-003", "FR-COLLAB-010")
async def test_a_viewer_reads_the_published_content_and_never_the_draft(
    api_site: ApiSite,
) -> None:
    workspace_id, people = await team(api_site)
    document_id = await a_document(api_site, workspace_id, people["ada"])
    path = path_of(document_id, "content")
    await edit(api_site, document_id, workspace_id, people["bob"], title("Published"))
    async with await api_site.session("carol") as carol, await api_site.session("bob") as bob:
        # Before the first publication the document is not available to a viewer.
        for params in ({}, {"version": "published"}):
            assert (await carol.get(path, params=params)).status_code == 404, params
        published = await bob.post(path_of(document_id, "publish"))
        assert published.status_code == 200, published.text
        await edit(api_site, document_id, workspace_id, people["bob"], title("Draft"))
        for params in ({}, {"version": "published"}):
            answer = await carol.get(path, params=params)
            assert answer.status_code == 200, params
            assert answer.json()["content"]["title"] == "Published"
        # The draft and any numbered version are for editors.
        for version in ("draft", "1"):
            assert (await carol.get(path, params={"version": version})).status_code == 403
        draft = await bob.get(path, params={"version": "draft"})
        assert draft.json()["content"]["title"] == "Draft"
    async with await api_site.session("dan") as dan:
        assert (await dan.get(path)).status_code == 404
        assert (await dan.get(path, params={"version": "draft"})).status_code == 404


@pytest.mark.req("FR-VER-002", "FR-VER-003")
async def test_a_version_is_read_by_number_and_is_what_the_core_gives_for_its_state(
    api_site: ApiSite,
) -> None:
    workspace_id, people = await team(api_site)
    document_id = await a_document(api_site, workspace_id, people["ada"])
    path = path_of(document_id, "content")
    await edit(api_site, document_id, workspace_id, people["bob"], title("One"))
    await cut(api_site, document_id, workspace_id)
    await edit(api_site, document_id, workspace_id, people["bob"], title("Two"))
    await cut(api_site, document_id, workspace_id)
    first, _ = await stored_versions(api_site, document_id)
    async with await api_site.session("bob") as bob:
        answer = await bob.get(path, params={"version": "1"})
        assert answer.status_code == 200
        assert answer.content == datalab_core.materialise("scratch", bytes(first.state), [])
        assert (await bob.get(path, params={"version": "2"})).json()["content"]["title"] == "Two"
        for missing in ("3", "0", "latest", "-1", "1.5", "\u0661", "9" * 12, ""):
            assert (await bob.get(path, params={"version": missing})).status_code == 404, missing
    async with await api_site.token("bob", ["read"]) as script:
        assert (await script.get(path, params={"version": "1"})).status_code == 200
    async with await api_site.token("bob", ["run"]) as script:
        assert (await script.get(path, params={"version": "1"})).status_code == 403


# --- Criterion 3: the comparison ----------------------------------------------------------


@pytest.mark.req("FR-VER-002")
async def test_the_comparison_lists_exactly_what_was_added_removed_and_changed(
    api_site: ApiSite,
) -> None:
    workspace_id, people = await team(api_site)
    document_id = await a_document(api_site, workspace_id, people["ada"])
    user = people["bob"]
    await edit(api_site, document_id, workspace_id, user, item("i_keepme", "same"))
    await edit(api_site, document_id, workspace_id, user, item("i_change", "before"))
    await edit(api_site, document_id, workspace_id, user, item("i_remove", "gone"))
    await cut(api_site, document_id, workspace_id)

    def later(content: dict[str, Any]) -> None:
        content["items"] = [entry for entry in content["items"] if entry["id"] != "i_remove"]
        for entry in content["items"]:
            if entry["id"] == "i_change":
                entry["text"] = "after"
        content["items"].append({"id": "i_added1", "text": "new", "props": {}})

    await edit(api_site, document_id, workspace_id, user, later)
    await cut(api_site, document_id, workspace_id)
    path = path_of(document_id, "versions/2/diff")
    async with await api_site.session("bob") as bob:
        answer = await bob.get(path, params={"against": "1"})
        assert answer.status_code == 200, answer.text
        changes = {(entry["path"], entry["change"]) for entry in answer.json()["changes"]}
        assert changes == {
            ("items/i_added1", "added"),
            ("items/i_remove", "removed"),
            ("items/i_change/text", "changed"),
        }
        # Reversed, what was added is removed.
        back = await bob.get(path_of(document_id, "versions/1/diff"), params={"against": "2"})
        assert {(entry["path"], entry["change"]) for entry in back.json()["changes"]} == {
            ("items/i_added1", "removed"),
            ("items/i_remove", "added"),
            ("items/i_change/text", "changed"),
        }
        # The same version has no difference; the draft is the current one.
        same = await bob.get(path, params={"against": "2"})
        assert same.json() == {"changes": []}
        await edit(api_site, document_id, workspace_id, user, title("Newer"))
        draft = await bob.get(path, params={"against": "draft"})
        assert [(entry["path"], entry["change"]) for entry in draft.json()["changes"]] == [
            ("title", "changed")
        ]
        assert (await bob.get(path, params={"against": "published"})).status_code == 404
        assert (await bob.get(path, params={"against": "7"})).status_code == 404
        assert (
            await bob.get(path_of(document_id, "versions/9/diff"), params={"against": "1"})
        ).status_code == 404
        assert (await bob.get(path)).status_code == 400


@pytest.mark.req("FR-VER-002", "FR-WS-030")
async def test_the_comparison_needs_edit(api_site: ApiSite) -> None:
    workspace_id, people = await team(api_site)
    document_id = await a_document(api_site, workspace_id, people["ada"])
    await cut(api_site, document_id, workspace_id)
    path = path_of(document_id, "versions/1/diff")
    async with await api_site.session("carol") as carol:
        assert (await carol.get(path, params={"against": "1"})).status_code == 403
    async with await api_site.session("dan") as dan:
        assert (await dan.get(path, params={"against": "1"})).status_code == 404


# --- Criterion 4: publishing while someone types ------------------------------------------


@pytest.mark.req("FR-VER-003")
async def test_publishing_keeps_the_draft_and_the_published_content_never_changes(
    api_site: ApiSite,
) -> None:
    workspace_id, people = await team(api_site)
    document_id = await a_document(api_site, workspace_id, people["ada"])
    last = await edit(api_site, document_id, workspace_id, people["bob"], title("v1"))
    draft_before, _ = await state_of(api_site, document_id)
    async with await api_site.session("bob") as bob:
        answer = await bob.post(path_of(document_id, "publish"))
        assert answer.status_code == 200, answer.text
        body = answer.json()
        assert (body["number"], body["kind"], body["is_published"]) == (1, "named", True)
        assert body["authors"] == [str(people["bob"])]
        # The draft is untouched: same state, same rows.
        assert (await state_of(api_site, document_id))[0] == draft_before
        published_bytes = (await bob.get(path_of(document_id, "content"))).content
        await edit(api_site, document_id, workspace_id, people["bob"], title("v2"))
        await compact(api_site, document_id)
        assert (await bob.get(path_of(document_id, "content"))).content == published_bytes
        listed = (await bob.get(path_of(document_id, "versions"))).json()
    assert listed["published_number"] == 1
    assert listed["items"][0]["is_published"] is True
    (version,) = await stored_versions(api_site, document_id)
    assert version.covered_seq == last
    assert bytes(version.state) == draft_before
    assert published_bytes == datalab_core.materialise("scratch", draft_before, [])
    async with api_site.database.transaction() as connection:
        pointer = (
            await connection.execute(
                select(tables.document.c.published_version_id).where(
                    tables.document.c.id == document_id
                )
            )
        ).scalar_one()
    assert pointer == version.id


@pytest.mark.req("FR-VER-003")
async def test_a_second_publication_is_a_new_version_and_the_first_stays_as_it_was(
    api_site: ApiSite,
) -> None:
    workspace_id, people = await team(api_site)
    document_id = await a_document(api_site, workspace_id, people["ada"])
    await edit(api_site, document_id, workspace_id, people["bob"], title("v1"))
    async with await api_site.session("bob") as bob:
        first = (await bob.post(path_of(document_id, "publish"))).json()
        await edit(api_site, document_id, workspace_id, people["ada"], title("v2"))
        second = (await bob.post(path_of(document_id, "publish"))).json()
        assert (first["number"], second["number"]) == (1, 2)
        assert second["authors"] == [str(people["ada"])]
        content = await bob.get(path_of(document_id, "content"), params={"version": "1"})
        assert content.json()["content"]["title"] == "v1"
        assert (await bob.get(path_of(document_id, "content"))).json()["content"]["title"] == "v2"
        assert (await bob.get(path_of(document_id, "versions"))).json()["published_number"] == 2


@pytest.mark.req("FR-VER-003", "FR-VER-001")
async def test_an_editor_typing_while_another_publishes_loses_nothing(
    api_site: ApiSite, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An update stored after the publication read the draft is in the draft, and not in the
    published state, which is one consistent moment."""
    workspace_id, people = await team(api_site)
    document_id = await a_document(api_site, workspace_id, people["ada"])
    first = await edit(api_site, document_id, workspace_id, people["bob"], title("before"))
    original = versions.read_draft
    typed: list[int] = []

    async def read_then_type(connection: Any, identifier: uuid.UUID) -> Any:
        found = await original(connection, identifier)
        if not typed:
            typed.append(
                await edit(
                    api_site, document_id, workspace_id, people["ada"], item("i_typed1", "x")
                )
            )
        return found

    monkeypatch.setattr(versions, "read_draft", read_then_type)
    async with await api_site.session("bob") as bob:
        answer = await bob.post(path_of(document_id, "publish"))
        assert answer.status_code == 200, answer.text
        assert answer.json()["authors"] == [str(people["bob"])]
        published = (await bob.get(path_of(document_id, "content"))).json()["content"]
        draft = (await bob.get(path_of(document_id, "content"), params={"version": "draft"})).json()
    assert (published["title"], published["items"]) == ("before", [])
    assert [entry["id"] for entry in draft["content"]["items"]] == ["i_typed1"]
    (version,) = await stored_versions(api_site, document_id)
    assert version.covered_seq == first
    assert typed[0] > first


@pytest.mark.req("FR-VER-003", "FR-VER-001")
async def test_a_compaction_during_a_publication_makes_it_start_again_on_a_fresh_snapshot(
    api_site: ApiSite, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace_id, people = await team(api_site)
    document_id = await a_document(api_site, workspace_id, people["ada"])
    await edit(api_site, document_id, workspace_id, people["bob"], title("before"))
    original = versions.read_draft
    reads: list[int] = []

    async def read_then_compact(connection: Any, identifier: uuid.UUID) -> Any:
        found = await original(connection, identifier)
        reads.append(1)
        if len(reads) == 1:
            await edit(api_site, document_id, workspace_id, people["ada"], title("typed"))
            await cut(api_site, document_id, workspace_id)
            await compact(api_site, document_id)
        return found

    monkeypatch.setattr(versions, "read_draft", read_then_compact)
    async with await api_site.session("bob") as bob:
        answer = await bob.post(path_of(document_id, "publish"))
        assert answer.status_code == 200, answer.text
        content = (await bob.get(path_of(document_id, "content"))).json()["content"]
    # Started again: the version the sync service cut is number 1, and nothing was lost.
    assert len(reads) == 2
    assert content["title"] == "typed"
    assert answer.json()["number"] == 2
    assert [entry.number for entry in await stored_versions(api_site, document_id)] == [1, 2]


@pytest.mark.req("FR-VER-001")
async def test_a_number_the_sync_service_took_meanwhile_is_not_used_twice(
    api_site: ApiSite, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace_id, people = await team(api_site)
    document_id = await a_document(api_site, workspace_id, people["ada"])
    original = versions.read_draft
    reads: list[int] = []

    async def read_then_cut(connection: Any, identifier: uuid.UUID) -> Any:
        found = await original(connection, identifier)
        reads.append(1)
        if len(reads) == 1:
            await cut(api_site, document_id, workspace_id)
        return found

    monkeypatch.setattr(versions, "read_draft", read_then_cut)
    async with await api_site.session("bob") as bob:
        answer = await bob.post(path_of(document_id, "versions"), json={"name": "Mine"})
    assert answer.status_code == 201, answer.text
    assert answer.json()["number"] == 2
    assert len(reads) == 2
    assert [entry.number for entry in await stored_versions(api_site, document_id)] == [1, 2]


@pytest.mark.req("FR-VER-001")
async def test_a_race_that_never_ends_is_an_error_and_writes_nothing(
    api_site: ApiSite, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace_id, people = await team(api_site)
    document_id = await a_document(api_site, workspace_id, people["ada"])
    original = versions.read_draft

    async def always_behind(connection: Any, identifier: uuid.UUID) -> Any:
        found = await original(connection, identifier)
        await cut(api_site, document_id, workspace_id)
        return found

    monkeypatch.setattr(versions, "read_draft", always_behind)
    async with await api_site.session("bob") as bob:
        answer = await bob.post(path_of(document_id, "versions"), json={"name": "Mine"})
    assert answer.status_code == 500
    assert await events(api_site, "object.details_changed") == []


# --- Criterion 5: validation and the publish hook -----------------------------------------


@pytest.mark.req("FR-VER-003")
async def test_publishing_is_refused_with_the_problems_when_the_kind_does_not_validate(
    api_site: ApiSite, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace_id, people = await team(api_site)
    document_id = await a_document(api_site, workspace_id, people["ada"])
    await edit(api_site, document_id, workspace_id, people["bob"], title(""))
    ran: list[str] = []

    def validator(content: bytes) -> list[FieldProblem]:
        if json.loads(content)["content"]["title"] == "":
            return [FieldProblem("/content/title", "missing", "missing")]
        return []

    async def publisher(identifier: uuid.UUID, number: int) -> bool:
        ran.append(f"{identifier}:{number}")
        return False

    monkeypatch.setitem(hooks.VALIDATORS, "scratch", validator)
    monkeypatch.setitem(hooks.PUBLISHERS, "scratch", publisher)
    async with await api_site.session("bob") as bob:
        checked = await bob.post(path_of(document_id, "validate"))
        assert checked.status_code == 200
        assert checked.json() == {"problems": [{"path": "/content/title", "code": "missing"}]}
        refused = await bob.post(path_of(document_id, "publish"))
        assert refused.status_code == 422, refused.text
        assert refused.json()["errors"][0]["path"] == "/content/title"
        assert refused.json()["errors"][0]["code"] == "missing"
        # Nothing was published, recorded or run.
        assert await stored_versions(api_site, document_id) == []
        assert await events(api_site, "object.published") == []
        assert ran == []
        assert (await bob.get(path_of(document_id, "content"))).status_code == 404
        # Once the draft is valid, it is published and the effect runs after it.
        await edit(api_site, document_id, workspace_id, people["bob"], title("Named"))
        assert (await bob.post(path_of(document_id, "validate"))).json() == {"problems": []}
        done = await bob.post(path_of(document_id, "publish"))
    assert done.status_code == 200, done.text
    assert ran == [f"{document_id}:1"]


@pytest.mark.req("FR-VER-003")
async def test_a_refreshing_publication_answers_202_and_a_failing_effect_keeps_it(
    api_site: ApiSite, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace_id, people = await team(api_site)
    document_id = await a_document(api_site, workspace_id, people["ada"])
    outcomes: Iterator[bool | Exception] = iter([True, RuntimeError("the effect failed")])

    async def publisher(identifier: uuid.UUID, number: int) -> bool:
        outcome = next(outcomes)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setitem(hooks.PUBLISHERS, "scratch", publisher)
    async with await api_site.session("bob") as bob:
        started = await bob.post(path_of(document_id, "publish"))
        assert (started.status_code, started.json()["number"]) == (202, 1)
        failed = await bob.post(path_of(document_id, "publish"))
        assert (failed.status_code, failed.json()["number"]) == (200, 2)
        assert (await bob.get(path_of(document_id, "versions"))).json()["published_number"] == 2


@pytest.mark.req("FR-VER-003", "FR-WS-030")
async def test_validation_and_publication_are_for_editors(api_site: ApiSite) -> None:
    workspace_id, people = await team(api_site)
    document_id = await a_document(api_site, workspace_id, people["ada"])
    async with await api_site.session("carol") as carol:
        for tail in ("validate", "publish"):
            assert (await carol.post(path_of(document_id, tail))).status_code == 403
    async with await api_site.session("dan") as dan:
        for tail in ("validate", "publish"):
            assert (await dan.post(path_of(document_id, tail))).status_code == 404
    async with await api_site.session("bob") as bob:
        for tail in ("validate", "publish"):
            assert (await bob.post(path_of(uuid.uuid7(), tail))).status_code == 404
    async with await api_site.token("bob", ["read"]) as script:
        assert (await script.post(path_of(document_id, "validate"))).status_code == 403
        assert (await script.post(path_of(document_id, "publish"))).status_code == 403
    async with await api_site.token("bob", ["write"]) as script:
        assert (await script.post(path_of(document_id, "validate"))).status_code == 200
    assert await stored_versions(api_site, document_id) == []


# --- Criterion 6: audit and events --------------------------------------------------------


@pytest.mark.req("FR-VER-003", "FR-COLLAB-010")
async def test_publishing_is_audited_and_tells_the_viewers(api_site: ApiSite) -> None:
    workspace_id, people = await team(api_site)
    document_id = await a_document(api_site, workspace_id, people["ada"])
    async with await api_site.session("carol") as carol:
        assert (await carol.post(path_of(document_id, "publish"))).status_code == 403
    assert await events(api_site, "object.published") == []
    async with api_site.database.transaction() as connection:
        denied = (
            (
                await connection.execute(
                    select(tables.audit_event.c.actor_id).where(
                        tables.audit_event.c.event == "object.published",
                        tables.audit_event.c.outcome == "denied",
                    )
                )
            )
            .scalars()
            .all()
        )
    assert denied == [people["carol"]]
    api_site.valkey.streams.clear()
    async with await api_site.session("bob") as bob:
        assert (await bob.post(path_of(document_id, "publish"))).status_code == 200
    (event,) = await events(api_site, "object.published")
    assert event.object_id == document_id
    assert event.object_type == "sheet"
    assert event.actor_id == people["bob"]
    assert event.workspace_id == workspace_id
    assert event.details == {"version": 1}
    sent = [decode(fields) for _id, fields in api_site.valkey.streams.get(STREAM, [])]
    (published,) = [entry for entry in sent if entry is not None]
    assert published.type == "document.published"
    assert dict(published.data) == {"document_id": str(document_id), "version": 1}


# --- The history belongs to the document --------------------------------------------------


@pytest.mark.req("FR-VER-001")
async def test_a_version_cannot_be_changed_or_removed_but_goes_with_its_document(
    api_site: ApiSite,
) -> None:
    workspace_id, people = await team(api_site)
    document_id = await a_document(api_site, workspace_id, people["ada"])
    async with await api_site.session("bob") as bob:
        assert (await bob.post(path_of(document_id, "publish"))).status_code == 200
    runtime = api_site.database.runtime()
    for statement in (
        "UPDATE doc_version SET name = 'x'",
        "DELETE FROM doc_version",
        "UPDATE document SET snapshot = ''",
    ):
        with pytest.raises(Exception, match="permission denied"):
            async with runtime.transaction() as connection:
                await connection.execute(text(statement))
    # The object's purge removes the document, its versions and the pointer between them.
    async with api_site.database.transaction() as connection:
        await connection.execute(delete(tables.object_).where(tables.object_.c.id == document_id))
        remaining = (
            await connection.execute(select(func.count()).select_from(tables.doc_version))
        ).scalar_one()
    assert remaining == 0


# --- Review fixes (round 1) ---------------------------------------------------------------


@pytest.mark.req("FR-VER-001", "FR-VER-003")
async def test_a_nul_in_a_text_is_published_named_and_served_byte_for_byte(
    api_site: ApiSite,
) -> None:
    workspace_id, people = await team(api_site)
    document_id = await a_document(api_site, workspace_id, people["ada"])
    await edit(api_site, document_id, workspace_id, people["bob"], title("a\u0000b"))
    state, _ = await state_of(api_site, document_id)
    exact = datalab_core.materialise("scratch", state, [])
    assert b"\\u0000" in exact
    async with await api_site.session("bob") as bob, await api_site.session("carol") as carol:
        assert (
            await bob.post(path_of(document_id, "versions"), json={"name": "N"})
        ).status_code == 201
        assert (await bob.post(path_of(document_id, "publish"))).status_code == 200
        for client, version in ((bob, "1"), (bob, "2"), (carol, "published")):
            answer = await client.get(path_of(document_id, "content"), params={"version": version})
            assert answer.status_code == 200
            assert answer.content == exact
    assert [bytes(row.materialised) for row in await stored_versions(api_site, document_id)] == [
        exact,
        exact,
    ]


@pytest.mark.req("FR-VER-001")
async def test_a_concurrent_audited_write_does_not_use_up_the_publication_retries(
    api_site: ApiSite, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace_id, people = await team(api_site)
    document_id = await a_document(api_site, workspace_id, people["ada"])
    monkeypatch.setattr(versions, "ATTEMPTS", 1)  # no second chance
    other = Entry(
        event="object.created",
        actor=Actor.user(people["ada"]),
        auth=Auth.session(),
        workspace_id=workspace_id,
        object_type="sheet",
        object_id=uuid.uuid7(),
    )

    async def publish() -> int:
        async with await api_site.session("bob") as bob:
            return (await bob.post(path_of(document_id, "publish"))).status_code

    # Another request holds the chain while the publication starts, and commits its entry: the
    # publication waits for the chain before it takes its snapshot, so its head is current.
    async with api_site.database.runtime().transaction() as holder:
        await audit.record(holder, other)
        publishing = asyncio.create_task(publish())
        await asyncio.sleep(0.5)
        assert not publishing.done()
    assert await publishing == 200
    (event,) = await events(api_site, "object.published")
    assert event.details == {"version": 1}


@pytest.mark.req("FR-VER-001")
async def test_a_cursor_of_another_document_is_refused(api_site: ApiSite) -> None:
    workspace_id, people = await team(api_site)
    mine = await a_document(api_site, workspace_id, people["ada"])
    other = await a_document(api_site, workspace_id, people["ada"])
    for document_id in (mine, other):
        for words in ("a", "b"):
            await edit(api_site, document_id, workspace_id, people["bob"], title(words))
            await cut(api_site, document_id, workspace_id)
    async with await api_site.session("bob") as bob:
        page = (await bob.get(path_of(other, "versions"), params={"limit": 1})).json()
        answer = await bob.get(
            path_of(mine, "versions"), params={"cursor": page["next_cursor"], "limit": 1}
        )
    assert answer.status_code == 400
