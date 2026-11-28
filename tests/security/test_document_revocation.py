# SPDX-License-Identifier: AGPL-3.0-or-later
"""A connected user who loses access is told to the sync service within 5 seconds (WP-M1-37,
acceptance criterion 4; #158, decision 4; FR-WS-030, T-API-08).

The API service rechecks every open `doc_session` row after a change that can reduce access, and
once a minute; for each that lost its level it notifies `datalab_sync_revoke`, and for none that
keeps it.
"""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass

import datalab_core
import pytest
from datalab_api.db import migrate, tables
from datalab_api.documents import service as documents
from datalab_common import listen
from datalab_common.clock import SystemClock
from datalab_common.testing_postgres import ScratchDatabase
from sqlalchemy import Delete, Update, delete, insert, update

pytestmark = pytest.mark.anyio

REVOKE = "datalab_sync_revoke"
PERMISSIONS = "datalab_permissions"


@dataclass
class Room:
    """A workspace with a document, people with a role in it, and a session of each."""

    database: ScratchDatabase
    workspace_id: uuid.UUID
    object_id: uuid.UUID
    people: dict[str, uuid.UUID]
    sessions: dict[str, uuid.UUID]
    group_id: uuid.UUID


async def open_session(room: Room, name: str, access: str, key: str | None = None) -> uuid.UUID:
    """What the sync service does when a connection authenticates."""
    session_id = uuid.uuid7()
    async with room.database.sync().transaction() as connection:
        await connection.execute(
            insert(tables.doc_session).values(
                id=session_id,
                document_id=room.object_id,
                user_id=room.people[name],
                access=access,
                opened_at=SystemClock().now(),
            )
        )
    room.sessions[key or name] = session_id
    return session_id


@pytest.fixture
async def room(database: ScratchDatabase) -> Room:
    await migrate.upgrade(database.engine)
    people = {name: uuid.uuid7() for name in ("ada", "bob", "carol", "dan", "erin")}
    workspace_id, object_id, group_id = uuid.uuid7(), uuid.uuid7(), uuid.uuid7()
    async with database.transaction() as connection:
        for name, user_id in people.items():
            await connection.execute(
                insert(tables.user).values(
                    id=user_id,
                    email=f"{name}@example.org",
                    display_name=name,
                    subject=name,
                    origin="federated",
                )
            )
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
        # Dan is an editor through a group; erin has a grant on the document alone.
        await connection.execute(insert(tables.group).values(id=group_id, name="g", origin="local"))
        await connection.execute(
            insert(tables.group_member).values(group_id=group_id, user_id=people["dan"])
        )
        await connection.execute(
            insert(tables.workspace_member).values(
                workspace_id=workspace_id,
                principal_id=group_id,
                principal_type="group",
                role="editor",
            )
        )
        await connection.execute(
            insert(tables.object_).values(
                id=object_id,
                workspace_id=workspace_id,
                type="sheet",
                name="doc",
                owner_id=people["ada"],
            )
        )
        await connection.execute(
            insert(tables.document).values(
                id=object_id,
                workspace_id=workspace_id,
                kind="scratch",
                schema_version=1,
                snapshot=datalab_core.create("scratch", 1),
            )
        )
        await connection.execute(
            insert(tables.permission).values(
                id=uuid.uuid7(),
                workspace_id=workspace_id,
                target_id=object_id,
                target_type="object",
                principal_id=people["erin"],
                principal_type="user",
                level="edit",
            )
        )
    found = Room(database, workspace_id, object_id, people, {}, group_id)
    for name, access in (
        ("ada", "write"),
        ("bob", "write"),
        ("carol", "read"),
        ("dan", "write"),
        ("erin", "write"),
    ):
        await open_session(found, name, access)
    return found


class Heard:
    """The notifications of a channel, as the sync service would receive them."""

    def __init__(self) -> None:
        self.payloads: asyncio.Queue[str] = asyncio.Queue()

    async def revoked(self, *, timeout: float = 5.0) -> dict[str, str]:
        found: dict[str, str] = json.loads(await asyncio.wait_for(self.payloads.get(), timeout))
        return found

    async def quiet(self) -> bool:
        """Whether nothing more arrives, after a moment for a notification to travel."""
        await asyncio.sleep(0.3)
        return self.payloads.empty()


@pytest.fixture
async def heard(room: Room) -> AsyncIterator[Heard]:
    found = Heard()
    async with listen.listening(room.database.runtime(), REVOKE, found.payloads.put_nowait):
        yield found


async def lost(room: Room, heard: Heard) -> set[str]:
    """Recheck, and the sessions the sync service was told to close."""
    revoker = documents.Revoker(room.database.runtime())
    returned = await revoker.recheck()
    names = {str(session_id) for session_id in returned}
    told: set[str] = set()
    for _ in returned:
        payload = await heard.revoked()
        assert payload["reason"] == "permission_lost"
        assert set(payload) == {"session", "reason"}
        told.add(payload["session"])
    assert told == names
    assert await heard.quiet()
    return told


def ids(room: Room, *names: str) -> set[str]:
    return {str(room.sessions[name]) for name in names}


@pytest.mark.req("FR-WS-030", "T-API-08")
async def test_nobody_is_told_while_everyone_keeps_their_level(room: Room, heard: Heard) -> None:
    assert await lost(room, heard) == set()


@pytest.mark.req("FR-WS-030", "T-API-08")
async def test_a_member_removed_from_the_workspace_loses_their_session(
    room: Room, heard: Heard
) -> None:
    async with room.database.transaction() as connection:
        await connection.execute(
            delete(tables.workspace_member).where(
                tables.workspace_member.c.principal_id == room.people["bob"]
            )
        )
    assert await lost(room, heard) == ids(room, "bob")


@pytest.mark.req("FR-WS-030", "T-API-08")
async def test_a_write_session_reduced_to_view_is_closed_and_a_read_session_stays(
    room: Room, heard: Heard
) -> None:
    await open_session(room, "bob", "read", key="bob-read")
    async with room.database.transaction() as connection:
        await connection.execute(
            update(tables.workspace_member)
            .where(tables.workspace_member.c.principal_id == room.people["bob"])
            .values(role="viewer")
        )
    assert await lost(room, heard) == ids(room, "bob")


@pytest.mark.req("FR-WS-030", "T-API-08")
async def test_a_read_session_is_lost_with_the_last_way_to_view(room: Room, heard: Heard) -> None:
    async with room.database.transaction() as connection:
        await connection.execute(
            delete(tables.workspace_member).where(
                tables.workspace_member.c.principal_id == room.people["carol"]
            )
        )
    assert await lost(room, heard) == ids(room, "carol")


@pytest.mark.req("FR-WS-030", "T-API-08")
async def test_a_removed_grant_closes_the_session_it_alone_allowed(
    room: Room, heard: Heard
) -> None:
    async with room.database.transaction() as connection:
        await connection.execute(
            delete(tables.permission).where(tables.permission.c.principal_id == room.people["erin"])
        )
    assert await lost(room, heard) == ids(room, "erin")


@pytest.mark.req("FR-WS-030", "T-API-08")
async def test_leaving_the_group_that_gave_the_role_closes_the_session(
    room: Room, heard: Heard
) -> None:
    async with room.database.transaction() as connection:
        await connection.execute(
            delete(tables.group_member).where(tables.group_member.c.user_id == room.people["dan"])
        )
    assert await lost(room, heard) == ids(room, "dan")


@pytest.mark.req("FR-WS-030", "T-API-08")
async def test_a_deactivated_user_loses_every_session(room: Room, heard: Heard) -> None:
    await open_session(room, "ada", "read", key="ada-read")
    async with room.database.transaction() as connection:
        await connection.execute(
            update(tables.user)
            .where(tables.user.c.id == room.people["ada"])
            .values(status="deactivated")
        )
    assert await lost(room, heard) == ids(room, "ada", "ada-read")


@pytest.mark.req("FR-WS-030", "T-API-08")
async def test_a_deleted_account_loses_its_sessions(room: Room, heard: Heard) -> None:
    async with room.database.transaction() as connection:
        await connection.execute(
            delete(tables.group_member).where(tables.group_member.c.user_id == room.people["dan"])
        )
        await connection.execute(
            delete(tables.workspace_member).where(
                tables.workspace_member.c.principal_id == room.group_id
            )
        )
        await connection.execute(delete(tables.user).where(tables.user.c.id == room.people["dan"]))
    assert await lost(room, heard) == ids(room, "dan")


@pytest.mark.req("FR-WS-030", "T-API-08")
async def test_an_object_deleted_or_moved_out_of_reach_closes_the_sessions(
    room: Room, heard: Heard
) -> None:
    async with room.database.transaction() as connection:
        await connection.execute(
            update(tables.object_)
            .where(tables.object_.c.id == room.object_id)
            .values(deleted_at=SystemClock().now())
        )
    assert await lost(room, heard) == ids(room, "ada", "bob", "carol", "dan", "erin")


@pytest.mark.req("FR-WS-030", "T-API-08")
async def test_a_purged_document_closes_the_sessions_left_behind(room: Room, heard: Heard) -> None:
    async with room.database.transaction() as connection:
        await connection.execute(
            delete(tables.object_).where(tables.object_.c.id == room.object_id)
        )
    assert await lost(room, heard) == ids(room, "ada", "bob", "carol", "dan", "erin")


@pytest.mark.req("FR-WS-030", "T-API-08")
async def test_a_session_already_told_is_not_told_again_at_once(room: Room, heard: Heard) -> None:
    revoker = documents.Revoker(room.database.runtime())
    async with room.database.transaction() as connection:
        await connection.execute(
            delete(tables.workspace_member).where(
                tables.workspace_member.c.principal_id == room.people["bob"]
            )
        )
    assert await revoker.recheck() == [room.sessions["bob"]]
    assert await revoker.recheck() == []
    assert await heard.revoked() == {
        "session": str(room.sessions["bob"]),
        "reason": "permission_lost",
    }
    assert await heard.quiet()


@pytest.mark.req("FR-WS-030", "T-API-08")
async def test_a_change_is_announced_only_when_it_commits(room: Room) -> None:
    """The trigger notifies in the transaction of the change: nothing before the commit, and
    nothing at all for a change that rolls back."""
    seen = Heard()
    async with listen.listening(room.database.runtime(), PERMISSIONS, seen.payloads.put_nowait):
        async with room.database.engine.connect() as connection:
            transaction = await connection.begin()
            await connection.execute(
                delete(tables.workspace_member).where(
                    tables.workspace_member.c.principal_id == room.people["bob"]
                )
            )
            assert await seen.quiet()
            await transaction.rollback()
        assert await seen.quiet()
        async with room.database.transaction() as connection:
            await connection.execute(
                delete(tables.workspace_member).where(
                    tables.workspace_member.c.principal_id == room.people["bob"]
                )
            )
        assert await asyncio.wait_for(seen.payloads.get(), 5.0) == ""


def reduction(room: Room, change: str) -> Delete | Update:
    """A statement that reduces someone's access, by the table it changes."""
    if change == "workspace_member":
        return delete(tables.workspace_member).where(
            tables.workspace_member.c.principal_id == room.people["carol"]
        )
    if change == "group_member":
        return delete(tables.group_member)
    if change == "permission":
        return delete(tables.permission)
    return (
        update(tables.user)
        .where(tables.user.c.id == room.people["bob"])
        .values(status="deactivated")
    )


@pytest.mark.req("FR-WS-030", "T-API-08")
@pytest.mark.parametrize("change", ["workspace_member", "group_member", "permission", "user"])
async def test_every_change_that_reduces_access_is_announced(room: Room, change: str) -> None:
    seen = Heard()
    async with listen.listening(room.database.runtime(), PERMISSIONS, seen.payloads.put_nowait):
        async with room.database.transaction() as connection:
            await connection.execute(reduction(room, change))
        assert await asyncio.wait_for(seen.payloads.get(), 5.0) == ""


@pytest.mark.req("FR-WS-030", "T-API-08")
async def test_a_removed_member_is_told_within_five_seconds_of_the_commit(
    room: Room, heard: Heard
) -> None:
    """The whole path, in real time: the trigger, the listener, the recheck, the notification."""
    async with documents.serving(
        room.database.runtime(), SystemClock(), signing=None, interval=60.0
    ):
        await asyncio.sleep(0.2)  # the listener is connected
        async with room.database.transaction() as connection:
            await connection.execute(
                delete(tables.workspace_member).where(
                    tables.workspace_member.c.principal_id == room.people["bob"]
                )
            )
        assert await heard.revoked(timeout=5.0) == {
            "session": str(room.sessions["bob"]),
            "reason": "permission_lost",
        }
        assert await heard.quiet()


@pytest.mark.req("FR-WS-030", "T-API-08")
async def test_a_lost_notification_is_repaired_by_the_periodic_recheck(
    room: Room, heard: Heard
) -> None:
    """A change made while the listener was away is found by the round that repeats."""
    async with room.database.transaction() as connection:
        await connection.execute(
            delete(tables.workspace_member).where(
                tables.workspace_member.c.principal_id == room.people["bob"]
            )
        )
    async with documents.serving(
        room.database.runtime(), SystemClock(), signing=None, interval=0.2
    ):
        assert await heard.revoked(timeout=5.0) == {
            "session": str(room.sessions["bob"]),
            "reason": "permission_lost",
        }


@pytest.mark.req("FR-WS-030", "T-API-08")
async def test_a_session_opened_after_the_change_is_closed_within_five_seconds(
    room: Room, heard: Heard
) -> None:
    """A user removed just before they connect still holds a token for up to 5 minutes: the new
    session is rechecked at once, not at the next round of the timer."""
    async with documents.serving(
        room.database.runtime(), SystemClock(), signing=None, interval=60.0
    ):
        await asyncio.sleep(0.5)  # the listener is connected, the first recheck is done
        async with room.database.sync().transaction() as connection:
            await connection.execute(delete(tables.doc_session))
        async with room.database.transaction() as connection:
            await connection.execute(
                delete(tables.workspace_member).where(
                    tables.workspace_member.c.principal_id == room.people["bob"]
                )
            )
        await asyncio.sleep(0.5)
        late = await open_session(room, "bob", "write", key="late")
        assert await heard.revoked(timeout=5.0) == {
            "session": str(late),
            "reason": "permission_lost",
        }
