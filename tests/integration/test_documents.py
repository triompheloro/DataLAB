# SPDX-License-Identifier: AGPL-3.0-or-later
"""Documents and document tokens through the API (WP-M1-37, acceptance criteria 1 to 3; #158,
decisions 2, 7 and 8; FR-COLLAB-001, FR-WS-030)."""

import json
import struct
import uuid
from datetime import timedelta
from typing import Any

import datalab_core
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from datalab_api.auth import signed
from datalab_api.db import tables
from datalab_api.documents import routes
from sqlalchemy import func, insert, select

from .conftest import ApiSite
from .test_catalogue_objects import events, team

pytestmark = pytest.mark.anyio

# An update, from a client of its own, that sets `settings.seed` of a scratch document to 0.5: the
# settings record is the item (7, 3) of an empty document made by client 7.
SET_SEED = (
    bytes([1, 1, 99, 0, 0x28, 0, 7, 3, 4])
    + b"seed"
    + bytes([1, 0x7C])
    + struct.pack(">f", 0.5)
    + bytes([0])
)


async def a_document(
    site: ApiSite, workspace_id: uuid.UUID, owner: uuid.UUID, *, folder_id: Any = None
) -> uuid.UUID:
    """A scratch document and its catalogue object, as `POST /documents` leaves them."""
    document_id = uuid.uuid7()
    async with site.database.transaction() as connection:
        await connection.execute(
            insert(tables.object_).values(
                id=document_id,
                workspace_id=workspace_id,
                folder_id=folder_id,
                type="sheet",
                name="Doc",
                owner_id=owner,
            )
        )
        await connection.execute(
            insert(tables.document).values(
                id=document_id,
                workspace_id=workspace_id,
                kind="scratch",
                schema_version=2,
                snapshot=datalab_core.create("scratch", 7),
            )
        )
    return document_id


def request(workspace_id: uuid.UUID, **values: Any) -> dict[str, Any]:
    return {"kind": "scratch", "name": "Budget", "workspace_id": str(workspace_id)} | values


# --- Criterion 1: creation ----------------------------------------------------------------


@pytest.mark.req("FR-COLLAB-001", "FR-WS-030")
async def test_an_editor_creates_a_document_with_its_catalogue_object(api_site: ApiSite) -> None:
    workspace_id, people = await team(api_site)
    async with await api_site.session("bob") as bob:
        folder = (
            await bob.post(
                "/api/v1/folders", json={"workspace_id": str(workspace_id), "name": "Plans"}
            )
        ).json()["id"]
        made = await bob.post("/api/v1/documents", json=request(workspace_id, folder_id=folder))
        assert made.status_code == 201, made.text
        body = made.json()
        assert made.headers["Location"] == f"/api/v1/documents/{body['id']}"
        assert body["kind"] == "scratch"
        assert body["name"] == "Budget"
        assert body["workspace_id"] == str(workspace_id)
        assert body["folder_id"] == folder
        assert body["my_permission"] == "manage"
        # The object is in the catalogue like any other, owned by its creator.
        found = await bob.get(f"/api/v1/objects/{body['id']}")
        assert found.status_code == 200
        assert found.json()["owner_id"] == str(people["bob"])
    async with api_site.database.transaction() as connection:
        row = (
            await connection.execute(
                select(tables.document).where(tables.document.c.id == uuid.UUID(body["id"]))
            )
        ).one()
        updates = (
            await connection.execute(select(func.count()).select_from(tables.doc_update))
        ).scalar_one()
    assert (row.kind, row.workspace_id, row.snapshot_seq, updates) == (
        "scratch",
        workspace_id,
        0,
        0,
    )
    # An empty document of its kind: the core reads it and gives its schema version.
    content = json.loads(datalab_core.materialise("scratch", bytes(row.snapshot), []))
    assert row.schema_version == content["schema_version"]
    assert content["content"]["title"] == ""


@pytest.mark.req("FR-COLLAB-001")
async def test_the_creation_is_recorded_as_an_object_created_event(api_site: ApiSite) -> None:
    workspace_id, people = await team(api_site)
    async with await api_site.session("bob") as bob:
        made = (await bob.post("/api/v1/documents", json=request(workspace_id))).json()
    (event,) = await events(api_site, "object.created")
    assert event.object_id == uuid.UUID(made["id"])
    assert event.object_type == "sheet"
    assert event.actor_id == people["bob"]
    assert event.workspace_id == workspace_id
    # No name and no content in the entry.
    assert event.details == {}


@pytest.mark.req("FR-COLLAB-001")
async def test_a_kind_the_core_does_not_know_is_refused_with_422(api_site: ApiSite) -> None:
    workspace_id, _ = await team(api_site)
    async with await api_site.session("bob") as bob:
        for kind in ("spreadsheet-of-doom", "recipe", "SCRATCH", ""):
            answer = await bob.post("/api/v1/documents", json=request(workspace_id, kind=kind))
            assert answer.status_code == 422, (kind, answer.text)
    async with api_site.database.transaction() as connection:
        assert (
            await connection.execute(select(func.count()).select_from(tables.document))
        ).scalar_one() == 0
    assert await events(api_site, "object.created") == []


@pytest.mark.req("FR-COLLAB-001", "FR-WS-030")
async def test_a_viewer_cannot_create_a_document_and_the_refusal_is_audited(
    api_site: ApiSite,
) -> None:
    workspace_id, people = await team(api_site)
    async with await api_site.session("carol") as carol:
        assert (
            await carol.post("/api/v1/documents", json=request(workspace_id))
        ).status_code == 403
    async with await api_site.session("dan") as dan:
        assert (await dan.post("/api/v1/documents", json=request(workspace_id))).status_code == 404
    async with api_site.database.transaction() as connection:
        assert (
            await connection.execute(select(func.count()).select_from(tables.document))
        ).scalar_one() == 0
        denied = (
            (
                await connection.execute(
                    select(tables.audit_event.c.actor_id).where(
                        tables.audit_event.c.event == "object.created",
                        tables.audit_event.c.outcome == "denied",
                    )
                )
            )
            .scalars()
            .all()
        )
    assert sorted(denied) == sorted([people["carol"], people["dan"]])


@pytest.mark.req("FR-COLLAB-001")
async def test_a_folder_of_another_workspace_or_a_wrong_body_is_refused(
    api_site: ApiSite,
) -> None:
    workspace_id, _ = await team(api_site)
    async with await api_site.session("bob") as bob:
        assert (
            await bob.post(
                "/api/v1/documents", json=request(workspace_id, folder_id=str(uuid.uuid7()))
            )
        ).status_code == 404
        for wrong in ({"name": ""}, {"name": "x" * 201}, {"extra": 1}, {"workspace_id": "nope"}):
            answer = await bob.post("/api/v1/documents", json=request(workspace_id) | wrong)
            assert answer.status_code == 400, (wrong, answer.text)


# --- Criterion 2: document tokens ---------------------------------------------------------


async def published_key(site: ApiSite, kid: str) -> Ed25519PublicKey:
    async with site.database.transaction() as connection:
        raw = (
            await connection.execute(
                select(tables.token_key.c.public_key).where(tables.token_key.c.kid == kid)
            )
        ).scalar_one()
    return Ed25519PublicKey.from_public_bytes(bytes(raw))


@pytest.mark.req("FR-COLLAB-001", "FR-WS-030")
async def test_an_editor_gets_a_write_token_that_a_published_key_verifies(
    api_site: ApiSite,
) -> None:
    workspace_id, people = await team(api_site)
    document_id = await a_document(api_site, workspace_id, people["ada"])
    async with await api_site.session("bob") as bob:
        answer = await bob.post(f"/api/v1/documents/{document_id}/token", json={"access": "write"})
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert set(body) == {"token", "expires_at", "access"}
    assert body["access"] == "write"
    assert (
        body["expires_at"].replace("Z", "+00:00")
        == (api_site.clock.now() + timedelta(minutes=5)).isoformat()
    )
    kid = jwt.get_unverified_header(body["token"])["kid"]
    claims = jwt.decode(
        body["token"],
        await published_key(api_site, kid),
        algorithms=["EdDSA"],
        audience="sync",
        issuer="https://datalab.example",
        options={"verify_exp": False, "verify_iat": False},
    )
    assert claims["sub"] == str(people["bob"])
    assert (claims["doc"], claims["access"], claims["kind"]) == (
        str(document_id),
        "write",
        "scratch",
    )
    assert claims["exp"] - claims["iat"] == 300
    assert set(claims) == {"iss", "aud", "sub", "iat", "exp", "jti", "doc", "access", "kind"}
    # The service's own verifier takes it too, at its own address.
    verified = signed.verify(
        api_site.keys,
        body["token"],
        issuer="https://datalab.example",
        audience="sync",
        now=api_site.clock.now(),
    )
    assert verified.bindings == {"doc": str(document_id), "access": "write", "kind": "scratch"}
    # Issuing writes no audit event (resources.md).
    assert await events(api_site, "object.created") == []
    async with api_site.database.transaction() as connection:
        names = set((await connection.execute(select(tables.audit_event.c.event))).scalars().all())
    assert not {name for name in names if name.startswith("document.")}


@pytest.mark.req("FR-COLLAB-001", "FR-WS-030")
async def test_a_viewer_gets_a_read_token_and_no_write_token(api_site: ApiSite) -> None:
    workspace_id, people = await team(api_site)
    document_id = await a_document(api_site, workspace_id, people["ada"])
    path = f"/api/v1/documents/{document_id}/token"
    async with await api_site.session("carol") as carol:
        read = await carol.post(path, json={"access": "read"})
        assert read.status_code == 200, read.text
        assert read.json()["access"] == "read"
        claims = jwt.decode(read.json()["token"], options={"verify_signature": False})
        assert (claims["access"], claims["sub"]) == ("read", str(people["carol"]))
        assert (await carol.post(path, json={"access": "write"})).status_code == 403


@pytest.mark.req("FR-WS-030")
async def test_others_are_refused_a_token_as_the_rules_say(api_site: ApiSite) -> None:
    workspace_id, people = await team(api_site)
    document_id = await a_document(api_site, workspace_id, people["ada"])
    path = f"/api/v1/documents/{document_id}/token"
    async with await api_site.session("dan") as dan:
        # Not a member: the document is not known to them, whichever access they ask for.
        assert (await dan.post(path, json={"access": "read"})).status_code == 404
        assert (await dan.post(path, json={"access": "write"})).status_code == 404
        assert (
            await dan.post(f"/api/v1/documents/{uuid.uuid7()}/token", json={"access": "read"})
        ).status_code == 404
    async with await api_site.session("bob") as bob:
        for wrong in ({}, {"access": "admin"}, {"access": "write", "extra": 1}):
            assert (await bob.post(path, json=wrong)).status_code == 400
    async with await api_site.token("bob", ["read", "write"]) as script:
        # A token for the sync channel is for a browser session only.
        assert (await script.post(path, json={"access": "read"})).status_code == 403


@pytest.mark.req("FR-WS-030")
async def test_without_a_usable_signing_key_no_token_is_issued(api_site: ApiSite) -> None:
    workspace_id, people = await team(api_site)
    document_id = await a_document(api_site, workspace_id, people["ada"])
    api_site.transport.app.state.signing.keys = None  # type: ignore[attr-defined]
    async with await api_site.session("bob") as bob:
        answer = await bob.post(f"/api/v1/documents/{document_id}/token", json={"access": "write"})
    assert answer.status_code == 503


@pytest.mark.req("FR-WS-030")
async def test_the_token_follows_the_object_it_belongs_to(api_site: ApiSite) -> None:
    workspace_id, people = await team(api_site)
    document_id = await a_document(api_site, workspace_id, people["ada"])
    async with await api_site.session("ada") as ada:
        assert (await ada.delete(f"/api/v1/objects/{document_id}")).status_code == 204
    async with await api_site.session("bob") as bob:
        answer = await bob.post(f"/api/v1/documents/{document_id}/token", json={"access": "write"})
        assert answer.status_code == 404


@pytest.mark.req("FR-WS-030")
async def test_an_object_that_is_not_a_document_has_no_token(api_site: ApiSite) -> None:
    workspace_id, people = await team(api_site)
    async with api_site.database.transaction() as connection:
        object_id = uuid.uuid7()
        await connection.execute(
            insert(tables.object_).values(
                id=object_id,
                workspace_id=workspace_id,
                type="dashboard",
                name="d",
                owner_id=people["ada"],
            )
        )
    async with await api_site.session("ada") as ada:
        answer = await ada.post(f"/api/v1/documents/{object_id}/token", json={"access": "write"})
    assert answer.status_code == 404


# --- Criterion 3: the draft content -------------------------------------------------------


@pytest.mark.req("FR-COLLAB-001")
async def test_the_draft_is_the_snapshot_with_the_stored_updates(api_site: ApiSite) -> None:
    workspace_id, people = await team(api_site)
    document_id = await a_document(api_site, workspace_id, people["ada"])
    path = f"/api/v1/documents/{document_id}/content"
    async with await api_site.session("bob") as bob:
        before = await bob.get(path, params={"version": "draft"})
        assert before.status_code == 200, before.text
        assert before.headers["content-type"] == "application/json"
        assert before.json()["content"]["settings"] == {}
        # The sync service stores an update; the next read includes it, compacted or not.
        async with api_site.database.sync().transaction() as connection:
            await connection.execute(
                insert(tables.doc_update).values(
                    document_id=document_id,
                    workspace_id=workspace_id,
                    update=SET_SEED,
                    user_id=people["bob"],
                    at=api_site.clock.now(),
                )
            )
        after = await bob.get(path, params={"version": "draft"})
    assert after.status_code == 200, after.text
    assert after.json()["content"]["settings"] == {"seed": 0.5}
    assert after.json()["kind"] == "scratch"
    # The same bytes as the core gives for the stored state, on every target (FR-COLLAB-003).
    async with api_site.database.transaction() as connection:
        snapshot = (
            await connection.execute(
                select(tables.document.c.snapshot).where(tables.document.c.id == document_id)
            )
        ).scalar_one()
    merged = datalab_core.merge_updates([bytes(snapshot), SET_SEED])
    assert after.content == datalab_core.materialise("scratch", merged, [])


@pytest.mark.req("FR-COLLAB-001", "FR-WS-030")
async def test_the_draft_needs_edit(api_site: ApiSite) -> None:
    workspace_id, people = await team(api_site)
    document_id = await a_document(api_site, workspace_id, people["ada"])
    path = f"/api/v1/documents/{document_id}/content"
    async with await api_site.session("carol") as carol:
        assert (await carol.get(path, params={"version": "draft"})).status_code == 403
    async with await api_site.session("dan") as dan:
        assert (await dan.get(path, params={"version": "draft"})).status_code == 404
    async with await api_site.token("bob", ["read"]) as script:
        assert (await script.get(path, params={"version": "draft"})).status_code == 200
    async with await api_site.token("bob", ["run"]) as script:
        assert (await script.get(path, params={"version": "draft"})).status_code == 403


@pytest.mark.req("FR-COLLAB-001")
@pytest.mark.parametrize("version", [None, "published", "3", "latest", ""])
async def test_other_versions_answer_404_until_versions_exist(
    api_site: ApiSite, version: str | None
) -> None:
    workspace_id, people = await team(api_site)
    document_id = await a_document(api_site, workspace_id, people["ada"])
    async with await api_site.session("bob") as bob:
        answer = await bob.get(
            f"/api/v1/documents/{document_id}/content",
            params={} if version is None else {"version": version},
        )
    assert answer.status_code == 404


async def compact(site: ApiSite, document_id: uuid.UUID, workspace_id: uuid.UUID) -> None:
    """What the sync service does: the snapshot takes the updates, and they are removed."""
    async with site.database.sync().transaction() as connection:
        found = (
            await connection.execute(
                select(tables.document.c.snapshot).where(tables.document.c.id == document_id)
            )
        ).scalar_one()
        last = (await connection.execute(select(func.max(tables.doc_update.c.seq)))).scalar_one()
        merged = datalab_core.merge_updates([bytes(found), SET_SEED])
        await connection.execute(
            tables.document.update()
            .where(tables.document.c.id == document_id)
            .values(snapshot=merged, snapshot_seq=last)
        )
        await connection.execute(tables.doc_update.delete())


@pytest.mark.req("FR-COLLAB-001")
async def test_a_compaction_between_the_two_reads_loses_no_update(
    api_site: ApiSite, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The draft reads the updates and the snapshot in two statements: a compaction that commits
    between them must not make the answer miss what it moved into the snapshot."""
    workspace_id, people = await team(api_site)
    document_id = await a_document(api_site, workspace_id, people["ada"])
    async with api_site.database.sync().transaction() as connection:
        await connection.execute(
            insert(tables.doc_update).values(
                document_id=document_id,
                workspace_id=workspace_id,
                update=SET_SEED,
                user_id=people["bob"],
                at=api_site.clock.now(),
            )
        )
    reads: list[str] = []

    def between(name: str, original: Any) -> Any:
        async def wrapper(*arguments: Any) -> Any:
            reads.append(name)
            if len(reads) == 2:  # the second read: the compaction commits just before it
                await compact(api_site, document_id, workspace_id)
            return await original(*arguments)

        return wrapper

    monkeypatch.setattr(routes, "stored_updates", between("updates", routes.stored_updates))
    monkeypatch.setattr(routes, "stored_document", between("document", routes.stored_document))
    async with await api_site.session("bob") as bob:
        answer = await bob.get(
            f"/api/v1/documents/{document_id}/content", params={"version": "draft"}
        )
    assert answer.status_code == 200, answer.text
    assert len(reads) == 2
    assert answer.json()["content"]["settings"] == {"seed": 0.5}


@pytest.mark.req("FR-COLLAB-001")
async def test_updates_already_in_the_snapshot_are_not_applied_again(api_site: ApiSite) -> None:
    """`snapshot_seq` says which updates the snapshot holds: one at or below it is ignored (here
    it could not even be read), one above it is merged."""
    workspace_id, people = await team(api_site)
    document_id = await a_document(api_site, workspace_id, people["ada"])
    async with api_site.database.sync().transaction() as connection:
        for update in (b"\xff not an update", SET_SEED):
            await connection.execute(
                insert(tables.doc_update).values(
                    document_id=document_id,
                    workspace_id=workspace_id,
                    update=update,
                    user_id=people["bob"],
                    at=api_site.clock.now(),
                )
            )
        first = (await connection.execute(select(func.min(tables.doc_update.c.seq)))).scalar_one()
    async with api_site.database.transaction() as connection:
        await connection.execute(
            tables.document.update()
            .where(tables.document.c.id == document_id)
            .values(snapshot_seq=first)
        )
    async with await api_site.session("bob") as bob:
        answer = await bob.get(
            f"/api/v1/documents/{document_id}/content", params={"version": "draft"}
        )
    assert answer.status_code == 200, answer.text
    assert answer.json()["content"]["settings"] == {"seed": 0.5}
