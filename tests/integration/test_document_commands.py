# SPDX-License-Identifier: AGPL-3.0-or-later
"""Restore and discard changes through the API (WP-M1-41; #172, decision 2; FR-VER-002, FR-VER-003,
FR-COLLAB-010). The API changes a draft only through a durable command the sync service handles
in the document's single writer (tested in crates/dl-sync); here the commands are inserted and
the sync service's answer is written as its role would."""

import asyncio
import json
import uuid
from typing import Any

import pytest
from datalab_api.audit import service as audit
from datalab_api.db import tables
from datalab_api.documents import hooks
from datalab_common.errors import FieldProblem
from datalab_common.listen import listening
from sqlalchemy import delete, insert, select, update
from sqlalchemy.exc import DBAPIError

from .conftest import ApiSite
from .test_catalogue_objects import events, team
from .test_document_versions import cut, edit, path_of, title
from .test_documents import a_document

pytestmark = pytest.mark.anyio


async def commands(site: ApiSite, document_id: uuid.UUID) -> list[Any]:
    async with site.database.transaction() as connection:
        return list(
            (
                await connection.execute(
                    select(tables.doc_command)
                    .where(tables.doc_command.c.document_id == document_id)
                    .order_by(tables.doc_command.c.created_at, tables.doc_command.c.id)
                )
            ).all()
        )


async def with_versions(
    site: ApiSite, workspace_id: uuid.UUID, people: dict[str, uuid.UUID]
) -> uuid.UUID:
    """A document with two automatic versions: 'One' and 'Two'."""
    document_id = await a_document(site, workspace_id, people["ada"])
    await edit(site, document_id, workspace_id, people["bob"], title("One"))
    await cut(site, document_id, workspace_id)
    await edit(site, document_id, workspace_id, people["ada"], title("Two"))
    await cut(site, document_id, workspace_id)
    return document_id


# --- Restore (acceptance criteria 1 and 5) -----------------------------------------------------


@pytest.mark.req("FR-VER-002")
async def test_restoring_a_version_inserts_a_command_and_answers_202_with_its_state(
    api_site: ApiSite,
) -> None:
    workspace_id, people = await team(api_site)
    document_id = await with_versions(api_site, workspace_id, people)
    async with await api_site.session("bob") as bob:
        answer = await bob.post(path_of(document_id, "versions/1/restore"))
        assert answer.status_code == 202, answer.text
        body = answer.json()
        assert set(body) == {"id", "kind", "state", "version", "reason"}
        assert (body["kind"], body["state"], body["version"], body["reason"]) == (
            "restore",
            "pending",
            None,
            None,
        )
        (row,) = await commands(api_site, document_id)
        assert str(row.id) == body["id"]
        assert (row.kind, row.version_number, row.status) == ("restore", 1, "pending")
        assert row.requested_by == people["bob"]
        assert row.workspace_id == workspace_id
        # The draft is not touched by the API: only the sync service writes it.
        content = await bob.get(path_of(document_id, "content"), params={"version": "draft"})
        assert content.json()["content"]["title"] == "Two"
        read = await bob.get(path_of(document_id, f"commands/{body['id']}"))
        assert read.status_code == 200
        assert read.json() == body


@pytest.mark.req("FR-VER-002")
async def test_the_sync_services_answer_is_readable_as_the_commands_state(
    api_site: ApiSite,
) -> None:
    workspace_id, people = await team(api_site)
    document_id = await with_versions(api_site, workspace_id, people)
    async with await api_site.session("bob") as bob:
        created = (await bob.post(path_of(document_id, "versions/1/restore"))).json()
        async with api_site.database.sync().transaction() as connection:
            await connection.execute(
                update(tables.doc_command)
                .where(tables.doc_command.c.id == uuid.UUID(created["id"]))
                .values(status="done", result_version=3, handled_at=api_site.clock.now())
            )
        done = (await bob.get(path_of(document_id, f"commands/{created['id']}"))).json()
        assert (done["state"], done["version"], done["reason"]) == ("done", 3, None)
        again = (await bob.post(path_of(document_id, "versions/2/restore"))).json()
        async with api_site.database.sync().transaction() as connection:
            await connection.execute(
                update(tables.doc_command)
                .where(tables.doc_command.c.id == uuid.UUID(again["id"]))
                .values(status="failed", reason="too_large", handled_at=api_site.clock.now())
            )
        failed = (await bob.get(path_of(document_id, f"commands/{again['id']}"))).json()
        assert (failed["state"], failed["version"], failed["reason"]) == (
            "failed",
            None,
            "too_large",
        )


@pytest.mark.req("FR-VER-002")
async def test_restoring_tells_the_sync_service_in_the_same_transaction(
    api_site: ApiSite,
) -> None:
    workspace_id, people = await team(api_site)
    document_id = await with_versions(api_site, workspace_id, people)
    heard: list[str] = []
    async with (
        listening(api_site.database, "datalab_sync_command", heard.append),
        await api_site.session("bob") as bob,
    ):
        answer = await bob.post(path_of(document_id, "versions/1/restore"))
        assert answer.status_code == 202
        for _ in range(50):
            if heard:
                break
            await asyncio.sleep(0.05)
    assert heard == [answer.json()["id"]]


@pytest.mark.req("FR-VER-002")
async def test_restoring_is_audited_without_any_value_in_the_same_transaction(
    api_site: ApiSite, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace_id, people = await team(api_site)
    document_id = await with_versions(api_site, workspace_id, people)
    async with await api_site.session("bob") as bob:
        assert (await bob.post(path_of(document_id, "versions/2/restore"))).status_code == 202
    (event,) = await events(api_site, "object.version_restored")
    assert event.details == {"version": 2}
    assert event.object_id == document_id
    assert event.actor_id == people["bob"]
    assert event.object_type == "sheet"
    assert event.workspace_id == workspace_id
    # A command whose audit entry cannot be written is not stored either.
    real = audit.record

    async def failing(*arguments: Any, **keywords: Any) -> None:
        if arguments[1].event == "object.version_restored":
            raise RuntimeError("the audit chain is unavailable")
        await real(*arguments, **keywords)

    monkeypatch.setattr(audit, "record", failing)
    async with await api_site.session("bob") as bob:
        try:
            refused = await bob.post(path_of(document_id, "versions/1/restore"))
            assert refused.status_code == 500
        except RuntimeError:  # the test transport hands the application's exception on
            pass
    assert len(await commands(api_site, document_id)) == 1


@pytest.mark.req("FR-VER-002")
async def test_restoring_a_version_that_does_not_exist_is_not_found_and_leaves_no_trace(
    api_site: ApiSite,
) -> None:
    workspace_id, people = await team(api_site)
    document_id = await with_versions(api_site, workspace_id, people)
    async with await api_site.session("bob") as bob:
        for number in ("3", "0", "-1"):
            answer = await bob.post(path_of(document_id, f"versions/{number}/restore"))
            assert answer.status_code in {404, 422}, (number, answer.text)
        other = await a_document(api_site, workspace_id, people["ada"])
        assert (await bob.post(path_of(other, "versions/1/restore"))).status_code == 404
    assert await commands(api_site, document_id) == []
    assert await commands(api_site, other) == []
    assert await events(api_site, "object.version_restored") == []


@pytest.mark.req("FR-VER-002", "FR-WS-030")
async def test_restoring_needs_edit_and_refusals_are_audited(api_site: ApiSite) -> None:
    workspace_id, people = await team(api_site)
    document_id = await with_versions(api_site, workspace_id, people)
    async with await api_site.session("carol") as carol:
        assert (await carol.post(path_of(document_id, "versions/1/restore"))).status_code == 403
    async with await api_site.session("dan") as dan:
        assert (await dan.post(path_of(document_id, "versions/1/restore"))).status_code == 404
    assert await commands(api_site, document_id) == []
    assert await events(api_site, "object.version_restored") == []
    async with api_site.database.transaction() as connection:
        denied = (
            (
                await connection.execute(
                    select(tables.audit_event.c.actor_id).where(
                        tables.audit_event.c.event == "object.version_restored",
                        tables.audit_event.c.outcome == "denied",
                    )
                )
            )
            .scalars()
            .all()
        )
    assert denied == [people["carol"]]


# --- Discard (acceptance criteria 2 and 5) -----------------------------------------------------


@pytest.mark.req("FR-VER-003", "FR-COLLAB-010")
async def test_discarding_changes_is_a_restore_of_the_published_version(
    api_site: ApiSite,
) -> None:
    workspace_id, people = await team(api_site)
    document_id = await a_document(api_site, workspace_id, people["ada"])
    await edit(api_site, document_id, workspace_id, people["bob"], title("Published"))
    async with await api_site.session("ada") as ada:
        assert (await ada.post(path_of(document_id, "publish"))).status_code == 200
        await edit(api_site, document_id, workspace_id, people["bob"], title("Draft"))
        await edit(api_site, document_id, workspace_id, people["ada"], title("Later"))
        answer = await ada.post(path_of(document_id, "discard-changes"))
        assert answer.status_code == 202, answer.text
        body = answer.json()
        assert (body["kind"], body["state"]) == ("discard", "pending")
        # What viewers read is untouched.
        carol = await api_site.session("carol")
        async with carol:
            read = await carol.get(path_of(document_id, "content"))
            assert read.json()["content"]["title"] == "Published"
    (_, row) = await commands(api_site, document_id)
    assert (row.kind, row.version_number, row.status) == ("discard", 1, "pending")
    assert row.requested_by == people["ada"]
    (event,) = await events(api_site, "object.version_restored")
    assert event.details == {"version": 1}
    assert event.actor_id == people["ada"]


@pytest.mark.req("FR-VER-003")
async def test_discarding_changes_before_any_publication_is_not_found(
    api_site: ApiSite,
) -> None:
    workspace_id, people = await team(api_site)
    document_id = await with_versions(api_site, workspace_id, people)
    async with await api_site.session("ada") as ada:
        assert (await ada.post(path_of(document_id, "discard-changes"))).status_code == 404
    assert await commands(api_site, document_id) == []
    assert await events(api_site, "object.version_restored") == []


@pytest.mark.req("FR-VER-003", "FR-WS-030")
async def test_discarding_changes_needs_edit(api_site: ApiSite) -> None:
    workspace_id, people = await team(api_site)
    document_id = await a_document(api_site, workspace_id, people["ada"])
    async with await api_site.session("ada") as ada:
        assert (await ada.post(path_of(document_id, "publish"))).status_code == 200
    for name, status in (("carol", 403), ("dan", 404)):
        async with await api_site.session(name) as someone:
            assert (
                await someone.post(path_of(document_id, "discard-changes"))
            ).status_code == status
    assert [row.kind for row in await commands(api_site, document_id)] == ["announce"]
    assert await events(api_site, "object.version_restored") == []


# --- The command's state belongs to its document ------------------------------------------------


@pytest.mark.req("FR-VER-002", "FR-WS-030")
async def test_a_commands_state_is_read_by_editors_of_its_document_only(
    api_site: ApiSite,
) -> None:
    workspace_id, people = await team(api_site)
    document_id = await with_versions(api_site, workspace_id, people)
    other = await a_document(api_site, workspace_id, people["ada"])
    async with await api_site.session("bob") as bob:
        created = (await bob.post(path_of(document_id, "versions/1/restore"))).json()
        # The identifier of a command of another document is not found, nor is a made-up one.
        assert (await bob.get(path_of(other, f"commands/{created['id']}"))).status_code == 404
        assert (await bob.get(path_of(document_id, f"commands/{uuid.uuid7()}"))).status_code == 404
    async with await api_site.session("carol") as carol:
        assert (
            await carol.get(path_of(document_id, f"commands/{created['id']}"))
        ).status_code == 403
    async with await api_site.session("dan") as dan:
        assert (
            await dan.get(path_of(document_id, f"commands/{created['id']}"))
        ).status_code == 404


@pytest.mark.req("FR-VER-001")
async def test_a_notice_for_the_editors_is_not_a_command_anyone_reads(
    api_site: ApiSite,
) -> None:
    workspace_id, people = await team(api_site)
    document_id = await a_document(api_site, workspace_id, people["ada"])
    async with await api_site.session("bob") as bob:
        assert (
            await bob.post(path_of(document_id, "versions"), json={"name": "Named"})
        ).status_code == 201
        (notice,) = await commands(api_site, document_id)
        assert notice.kind == "announce"
        assert (
            await bob.get(path_of(document_id, f"commands/{notice.id}"))
        ).status_code == 404


# --- Named versions and publications reach the editors (#172, decision 10) ----------------------


@pytest.mark.req("FR-VER-001", "FR-VER-003")
async def test_naming_and_publishing_leave_a_notice_for_the_sync_service(
    api_site: ApiSite,
) -> None:
    workspace_id, people = await team(api_site)
    document_id = await a_document(api_site, workspace_id, people["ada"])
    async with await api_site.session("bob") as bob:
        assert (
            await bob.post(path_of(document_id, "versions"), json={"name": "Named"})
        ).status_code == 201
        assert (await bob.post(path_of(document_id, "publish"))).status_code == 200
    first, second = await commands(api_site, document_id)
    assert [(row.kind, row.version_number, row.status) for row in (first, second)] == [
        ("announce", 1, "pending"),
        ("announce", 2, "pending"),
    ]
    assert first.requested_by == second.requested_by == people["bob"]


@pytest.mark.req("FR-VER-003")
async def test_a_publication_that_is_refused_leaves_no_notice(
    api_site: ApiSite, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace_id, people = await team(api_site)
    document_id = await a_document(api_site, workspace_id, people["ada"])
    monkeypatch.setitem(
        hooks.VALIDATORS, "scratch", lambda content: [FieldProblem("/title", "missing", "missing")]
    )
    async with await api_site.session("bob") as bob:
        assert (await bob.post(path_of(document_id, "publish"))).status_code == 422
    assert await commands(api_site, document_id) == []


# --- The roles --------------------------------------------------------------------------------


@pytest.mark.req("T-API-08")
async def test_the_sync_role_answers_a_command_and_nothing_else_of_it(
    api_site: ApiSite,
) -> None:
    workspace_id, people = await team(api_site)
    document_id = await with_versions(api_site, workspace_id, people)
    async with await api_site.session("bob") as bob:
        created = uuid.UUID((await bob.post(path_of(document_id, "versions/1/restore"))).json()["id"])
    sync = api_site.database.sync()
    async with sync.transaction() as connection:
        seen = (await connection.execute(select(tables.doc_command.c.id))).scalars().all()
        assert created in seen
        await connection.execute(
            update(tables.doc_command)
            .where(tables.doc_command.c.id == created)
            .values(applied_seq=1, status="done", result_version=3, handled_at=api_site.clock.now())
        )
    for statement in (
        update(tables.doc_command).values(version_number=2),
        update(tables.doc_command).values(requested_by=None),
        update(tables.doc_command).values(kind="discard"),
        delete(tables.doc_command),
        insert(tables.doc_command).values(
            id=uuid.uuid7(),
            document_id=document_id,
            workspace_id=workspace_id,
            kind="restore",
            version_number=1,
        ),
    ):
        with pytest.raises(DBAPIError) as refused:
            async with sync.transaction() as connection:
                await connection.execute(statement)
        assert "permission denied" in str(refused.value)
    # The API service never changes or removes a command either.
    for statement in (
        update(tables.doc_command).values(status="done"),
        delete(tables.doc_command),
    ):
        with pytest.raises(DBAPIError) as refused:
            async with api_site.database.transaction() as connection:
                await connection.execute(statement)
        assert "permission denied" in str(refused.value)


@pytest.mark.req("FR-VER-002")
async def test_a_command_goes_with_its_document_and_stays_in_its_workspace(
    api_site: ApiSite,
) -> None:
    workspace_id, people = await team(api_site)
    document_id = await with_versions(api_site, workspace_id, people)
    async with await api_site.session("bob") as bob:
        assert (await bob.post(path_of(document_id, "versions/1/restore"))).status_code == 202
    assert json.dumps([str(row.workspace_id) for row in await commands(api_site, document_id)]) == (
        json.dumps([str(workspace_id)])
    )
    async with api_site.database.transaction() as connection:
        await connection.execute(
            delete(tables.object_).where(tables.object_.c.id == document_id)
        )
    assert await commands(api_site, document_id) == []
