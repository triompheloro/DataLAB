# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the sync service reaches in PostgreSQL, and what it leaves for the API service
(WP-M1-37, acceptance criteria 5 and 6; #158, decisions 1, 5 and 6; T-API-08, FR-WS-052)."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path

import datalab_core
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from datalab_api.auth import signed
from datalab_api.db import migrate, tables
from datalab_api.documents import service as documents
from datalab_common.clock import ManualClock, SystemClock
from datalab_common.testing_postgres import ScratchDatabase
from sqlalchemy import TextClause, delete, func, insert, select, text, update
from sqlalchemy.exc import DBAPIError, ProgrammingError

pytestmark = pytest.mark.anyio

# A signed token has three dot-separated parts; it is built here, never written out whole.
TOKEN_LIKE = ".".join(["eyJhbGciOiJF" + "ZERTQSJ9", "eyJzdWIiOiJ4" + "In0", "c2lnbmF0" + "dXJl"])
SYNC_TABLES = {
    "doc_version": {"SELECT", "INSERT"},
    "doc_command": {"SELECT"},
    "document": {"SELECT"},
    "doc_update": {"SELECT", "INSERT", "DELETE"},
    "doc_session": {"SELECT", "INSERT", "DELETE"},
    "token_key": {"SELECT"},
    "audit_inbox": {"INSERT"},
}
PRIVILEGES = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")


@dataclass
class Site:
    database: ScratchDatabase
    user_id: uuid.UUID
    workspaces: tuple[uuid.UUID, uuid.UUID]
    documents: tuple[uuid.UUID, uuid.UUID]


@pytest.fixture
async def site(database: ScratchDatabase) -> AsyncIterator[Site]:
    """Two workspaces, each with a document."""
    await migrate.upgrade(database.engine)
    user_id = uuid.uuid7()
    workspaces = (uuid.uuid7(), uuid.uuid7())
    found = (uuid.uuid7(), uuid.uuid7())
    async with database.transaction() as connection:
        await connection.execute(
            insert(tables.user).values(
                id=user_id, email="a@example.org", display_name="a", subject="a", origin="federated"
            )
        )
        for workspace_id, document_id in zip(workspaces, found, strict=True):
            await connection.execute(insert(tables.workspace).values(id=workspace_id, name="w"))
            await connection.execute(
                insert(tables.object_).values(
                    id=document_id,
                    workspace_id=workspace_id,
                    type="sheet",
                    name="d",
                    owner_id=user_id,
                )
            )
            await connection.execute(
                insert(tables.document).values(
                    id=document_id,
                    workspace_id=workspace_id,
                    kind="scratch",
                    schema_version=2,
                    snapshot=datalab_core.create("scratch", 1),
                )
            )
    yield Site(database, user_id, workspaces, found)


# --- Criterion 6: the role of the sync service --------------------------------------------


async def privileges(database: ScratchDatabase, role: str) -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    async with database.transaction() as connection:
        for table in tables.metadata.sorted_tables:
            granted = {
                privilege
                for privilege in PRIVILEGES
                if (
                    await connection.execute(
                        text("SELECT has_table_privilege(:role, :table, :privilege)"),
                        {"role": role, "table": f'"{table.name}"', "privilege": privilege},
                    )
                ).scalar_one()
            }
            if granted:
                found[table.name] = granted
    return found


@pytest.mark.req("T-API-08")
async def test_the_sync_role_has_exactly_the_privileges_of_decision_6(site: Site) -> None:
    # `UPDATE` of three columns is a column privilege: it is checked below.
    assert await privileges(site.database, "datalab_sync") == SYNC_TABLES
    async with site.database.transaction() as connection:
        columns = {
            column: (
                await connection.execute(
                    text("SELECT has_column_privilege('datalab_sync', 'document', :c, 'UPDATE')"),
                    {"c": column},
                )
            ).scalar_one()
            for column in tables.document.c.keys()
        }
        answered = {
            column: (
                await connection.execute(
                    text(
                        "SELECT has_column_privilege('datalab_sync', 'doc_command', :c, 'UPDATE')"
                    ),
                    {"c": column},
                )
            ).scalar_one()
            for column in tables.doc_command.c.keys()
        }
        members = (
            await connection.execute(
                text(
                    "SELECT count(*) FROM pg_auth_members m JOIN pg_roles r ON r.oid = m.member "
                    "WHERE r.rolname = 'datalab_sync'"
                )
            )
        ).scalar_one()
    assert {name for name, allowed in columns.items() if allowed} == {
        "snapshot",
        "snapshot_seq",
        "schema_version",
    }
    # A command is answered, never rewritten (WP-M1-41).
    assert {name for name, allowed in answered.items() if allowed} == {
        "applied_seq",
        "status",
        "result_version",
        "reason",
        "handled_at",
    }
    # A member of no other role.
    assert members == 0


@pytest.mark.req("T-API-08")
async def test_the_sync_role_does_what_it_is_for(site: Site) -> None:
    sync = site.database.sync()
    session_id, update_id = uuid.uuid7(), uuid.uuid7()
    async with sync.transaction() as connection:
        # It reads every document, whatever the workspace: the token authorises the connection.
        found = (await connection.execute(select(tables.document.c.id))).scalars().all()
        assert set(found) == set(site.documents)
        await connection.execute(
            insert(tables.doc_update).values(
                document_id=site.documents[1],
                workspace_id=site.workspaces[1],
                update=b"u",
                user_id=site.user_id,
                at=SystemClock().now(),
            )
        )
        sequence = (await connection.execute(select(tables.doc_update.c.seq))).scalars().all()
        assert len(sequence) == 1
        # Compaction: a new snapshot at a sequence number, then the updates it holds are removed.
        await connection.execute(
            update(tables.document)
            .where(tables.document.c.id == site.documents[1])
            .values(snapshot=b"s", snapshot_seq=sequence[0], schema_version=3)
        )
        await connection.execute(delete(tables.doc_update))
        await connection.execute(
            insert(tables.doc_session).values(
                id=session_id,
                document_id=site.documents[0],
                user_id=site.user_id,
                access="write",
                opened_at=SystemClock().now(),
            )
        )
        assert (await connection.execute(select(tables.doc_session.c.id))).scalars().all() == [
            session_id
        ]
        await connection.execute(delete(tables.doc_session))
        await connection.execute(select(tables.token_key))
        await connection.execute(
            insert(tables.audit_inbox).values(
                id=update_id,
                event="document.token_refused",
                details={"reason": "expired"},
                at=SystemClock().now(),
            )
        )


@pytest.mark.req("T-API-08")
@pytest.mark.parametrize(
    "statement",
    [
        text("UPDATE document SET kind = 'sheet'"),
        text("UPDATE document SET workspace_id = workspace_id"),
        text("DELETE FROM document"),
        text(
            "INSERT INTO document (id, workspace_id, kind, schema_version, snapshot) "
            "VALUES (gen_random_uuid(), gen_random_uuid(), 'scratch', 1, ''::bytea)"
        ),
        text("UPDATE doc_update SET update = ''::bytea"),
        text("SELECT * FROM audit_inbox"),
        text("DELETE FROM audit_inbox"),
        text("UPDATE doc_session SET access = 'read'"),
        text("INSERT INTO token_key (kid, public_key) VALUES ('k', ''::bytea)"),
        text("DELETE FROM token_key"),
        text("SELECT * FROM object"),
        text('SELECT * FROM "user"'),
        text("SELECT * FROM audit_event"),
        text("INSERT INTO audit_event (seq) VALUES (1)"),
        text("SELECT * FROM session"),
        text("SELECT * FROM secret"),
        text("SELECT * FROM permission"),
        text("TRUNCATE doc_update"),
        text("CREATE TABLE evil (x int)"),
    ],
)
async def test_the_sync_role_cannot_do_anything_else(site: Site, statement: TextClause) -> None:
    with pytest.raises(ProgrammingError, match="permission denied"):
        async with site.database.sync().transaction() as connection:
            await connection.execute(statement)


@pytest.mark.req("T-API-08", "NFR-SEC-004")
async def test_the_policies_give_the_services_role_its_workspaces_and_the_sync_role_all(
    site: Site,
) -> None:
    """The `workspace_scope` policy covers the document tables for the services' role; the
    sync role has a policy of its own."""
    async with site.database.sync().transaction() as connection:
        await connection.execute(
            insert(tables.doc_update).values(
                document_id=site.documents[0],
                workspace_id=site.workspaces[0],
                update=b"u",
                user_id=None,
                at=SystemClock().now(),
            )
        )
        for table in (tables.document, tables.doc_update):
            count = (await connection.execute(select(func.count()).select_from(table))).scalar_one()
            assert count == (2 if table is tables.document else 1)
    async with site.database.runtime().transaction() as connection:
        for table in (tables.document, tables.doc_update):
            assert (
                await connection.execute(select(func.count()).select_from(table))
            ).scalar_one() == 0
        await connection.execute(
            text("SELECT set_config('datalab.workspaces', :w, true)"),
            {"w": str(site.workspaces[0])},
        )
        assert (await connection.execute(select(tables.document.c.id))).scalars().all() == [
            site.documents[0]
        ]
        assert (
            await connection.execute(select(func.count()).select_from(tables.doc_update))
        ).scalar_one() == 1
    # A write outside its workspaces is refused to the services' role too.
    with pytest.raises(DBAPIError, match="row-level security"):
        async with site.database.runtime().transaction() as connection:
            await connection.execute(
                text("SELECT set_config('datalab.workspaces', :w, true)"),
                {"w": str(site.workspaces[0])},
            )
            await connection.execute(
                insert(tables.document).values(
                    id=uuid.uuid7(),
                    workspace_id=site.workspaces[1],
                    kind="scratch",
                    schema_version=2,
                    snapshot=b"",
                )
            )


@pytest.mark.req("T-API-08")
async def test_a_document_goes_with_its_object_and_takes_its_updates(site: Site) -> None:
    async with site.database.sync().transaction() as connection:
        await connection.execute(
            insert(tables.doc_update).values(
                document_id=site.documents[0],
                workspace_id=site.workspaces[0],
                update=b"u",
                user_id=site.user_id,
                at=SystemClock().now(),
            )
        )
    async with site.database.transaction() as connection:
        await connection.execute(
            delete(tables.object_).where(tables.object_.c.id == site.documents[0])
        )
        assert (
            await connection.execute(select(func.count()).select_from(tables.document))
        ).scalar_one() == 1
        assert (
            await connection.execute(select(func.count()).select_from(tables.doc_update))
        ).scalar_one() == 0


# --- Criterion 5: the audit inbox ---------------------------------------------------------


async def refuse(site: Site, **details: object) -> uuid.UUID:
    """What the sync service writes when it refuses an `auth` or a `refresh`."""
    row_id = uuid.uuid7()
    async with site.database.sync().transaction() as connection:
        await connection.execute(
            insert(tables.audit_inbox).values(
                id=row_id, event="document.token_refused", details=details, at=SystemClock().now()
            )
        )
    return row_id


async def chain(site: Site) -> list[tuple[str, dict[str, object], str, uuid.UUID | None]]:
    async with site.database.transaction() as connection:
        rows = (
            await connection.execute(
                select(
                    tables.audit_event.c.event,
                    tables.audit_event.c.details,
                    tables.audit_event.c.outcome,
                    tables.audit_event.c.actor_id,
                )
                .where(tables.audit_event.c.event == "document.token_refused")
                .order_by(tables.audit_event.c.seq)
            )
        ).all()
    return [(row.event, row.details, row.outcome, row.actor_id) for row in rows]


async def inbox(site: Site) -> int:
    async with site.database.transaction() as connection:
        return (
            await connection.execute(select(func.count()).select_from(tables.audit_inbox))
        ).scalar_one()


@pytest.mark.req("FR-WS-052", "T-API-08")
async def test_a_refusal_of_the_sync_service_becomes_an_entry_of_the_chain(site: Site) -> None:
    await refuse(
        site, reason="expired", document_id=str(site.documents[0]), user_id=str(site.user_id)
    )
    await refuse(site, reason="signature")
    assert (
        await documents.drain_inbox(site.database.runtime(), ManualClock(SystemClock().now())) == 2
    )
    assert await inbox(site) == 0
    entries = await chain(site)
    assert [(event, details, outcome) for event, details, outcome, _ in entries] == [
        (
            "document.token_refused",
            {
                "reason": "expired",
                "document_id": str(site.documents[0]),
                "user_id": str(site.user_id),
            },
            "denied",
        ),
        ("document.token_refused", {"reason": "signature"}, "denied"),
    ]
    assert entries[0][3] == site.user_id
    assert entries[1][3] is None
    # Nothing is written twice.
    assert (
        await documents.drain_inbox(site.database.runtime(), ManualClock(SystemClock().now())) == 0
    )
    assert len(await chain(site)) == 2


@pytest.mark.req("FR-WS-051", "T-API-08")
async def test_a_refusal_that_carries_more_than_it_may_is_written_without_it(site: Site) -> None:
    """Whatever the inbox holds, the chain gets a reason from a fixed vocabulary and identifiers
    only: no token, no data value."""
    hostile: dict[str, object] = {
        "reason": TOKEN_LIKE,
        "document_id": "not-a-uuid",
        "user_id": str(site.user_id),
        "token": TOKEN_LIKE,
        "text": "secret cell value",
    }
    await refuse(site, **hostile)
    await refuse(site)
    await documents.drain_inbox(site.database.runtime(), ManualClock(SystemClock().now()))
    assert [details for _, details, _, _ in await chain(site)] == [
        {"reason": "invalid", "user_id": str(site.user_id)},
        {"reason": "invalid"},
    ]
    assert await inbox(site) == 0


@pytest.mark.req("FR-WS-051", "T-API-08")
@pytest.mark.parametrize(
    "details",
    [
        {"reason": ["expired"]},
        {"reason": {"expired": True}},
        {"reason": 7},
        {"reason": None},
        {"reason": True, "document_id": ["x"], "user_id": {"a": 1}},
        {"reason": "expired", "document_id": 5, "user_id": None},
        {"reason": "expired", "user_id": "{" * 10},
        [],
        ["expired"],
        "expired",
        7,
        None,
    ],
)
async def test_a_row_of_any_shape_is_drained_and_never_stops_the_drain(
    site: Site, details: object
) -> None:
    """Rows are written by another service: whatever they hold, they are moved as `invalid` (or
    with the parts that are right), and the rows after them are moved too."""
    row_id = uuid.uuid7()
    async with site.database.sync().transaction() as connection:
        await connection.execute(
            insert(tables.audit_inbox).values(
                id=row_id, event="document.token_refused", details=details, at=SystemClock().now()
            )
        )
    await refuse(site, reason="expired")
    clock = ManualClock(SystemClock().now())
    assert await documents.drain_inbox(site.database.runtime(), clock) == 2
    assert await inbox(site) == 0
    found = [entry[1] for entry in await chain(site)]
    assert len(found) == 2
    right = isinstance(details, dict) and details.get("reason") == "expired"
    assert found[0]["reason"] == ("expired" if right else "invalid")
    assert found[1] == {"reason": "expired"}


@pytest.mark.req("FR-WS-052", "T-API-08")
async def test_the_inbox_is_drained_within_five_seconds_of_its_row(site: Site) -> None:
    async with documents.serving(
        site.database.runtime(), SystemClock(), signing=None, interval=60.0
    ):
        await refuse(site, reason="malformed")
        async with asyncio.timeout(5):
            while await inbox(site):
                await asyncio.sleep(0.05)
    assert [details for _, details, _, _ in await chain(site)] == [{"reason": "malformed"}]


# --- Decision 1: the keys that verify document tokens -------------------------------------


async def published(site: Site) -> dict[str, bytes]:
    async with site.database.transaction() as connection:
        rows = (await connection.execute(select(tables.token_key))).all()
    return {row.kid: bytes(row.public_key) for row in rows}


def raw(key: Ed25519PrivateKey) -> bytes:
    return key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


@pytest.mark.req("FR-WS-030", "T-API-08")
async def test_the_accepted_public_keys_are_published_and_the_others_removed(site: Site) -> None:
    first, second = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    database = site.database.runtime()
    await documents.publish_keys(database, signed.SigningKeys(current=first))
    kid = signed.key_id(first.public_key())
    assert await published(site) == {kid: raw(first)}
    # Publishing again changes nothing.
    await documents.publish_keys(database, signed.SigningKeys(current=first))
    assert await published(site) == {kid: raw(first)}
    # A rotation: the new key signs, the old one is still accepted.
    await documents.publish_keys(
        database, signed.SigningKeys(current=second, previous=first.public_key())
    )
    assert await published(site) == {
        kid: raw(first),
        signed.key_id(second.public_key()): raw(second),
    }
    # Fifteen minutes later the previous key is gone.
    await documents.publish_keys(database, signed.SigningKeys(current=second))
    assert await published(site) == {signed.key_id(second.public_key()): raw(second)}


def write_key(path: Path, key: Ed25519PrivateKey) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    path.chmod(0o600)


@pytest.mark.req("FR-WS-030", "T-API-08")
async def test_the_keys_are_published_at_start_and_again_after_a_rotation(
    site: Site, tmp_path: Path
) -> None:
    first, second = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    write_key(tmp_path / signed.CURRENT_FILE, first)
    signing = documents.Signing(keys=None, issuer="https://datalab.example", path=tmp_path)
    async with documents.serving(
        site.database.runtime(), SystemClock(), signing=signing, interval=0.2
    ):
        assert await published(site) == {signed.key_id(first.public_key()): raw(first)}
        assert signing.keys is not None
        # `datalab rotate-key signing`: a new key signs, the old one stays as the previous one.
        write_key(tmp_path / signed.PREVIOUS_FILE, first)
        write_key(tmp_path / signed.CURRENT_FILE, second)
        async with asyncio.timeout(5):
            while len(await published(site)) != 2:
                await asyncio.sleep(0.05)
        assert signing.keys.current.public_key().public_bytes_raw() == raw(second)
    assert set(await published(site)) == {
        signed.key_id(first.public_key()),
        signed.key_id(second.public_key()),
    }


@pytest.mark.req("FR-WS-030")
async def test_a_key_that_cannot_be_read_stops_the_service_from_starting(
    site: Site, tmp_path: Path
) -> None:
    signing = documents.Signing(keys=None, issuer="https://datalab.example", path=tmp_path)
    with pytest.raises(signed.SigningKeyError):
        async with documents.serving(
            site.database.runtime(), SystemClock(), signing=signing, interval=60.0
        ):
            pytest.fail("the service started without a signing key")
