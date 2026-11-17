# SPDX-License-Identifier: AGPL-3.0-or-later
"""The audit log writer and its hash chain (WP-M1-10; audit.md).

Core area: written before the implementation. Threat covered: T-STO-03.
"""

import asyncio
import os
import uuid
from pathlib import Path

import pytest
from datalab_api.audit import service
from datalab_api.audit.schemas import Actor, AuditError, Auth, Entry
from datalab_api.db import migrate, tables
from datalab_common.testing_postgres import ScratchDatabase
from sqlalchemy import delete, insert, select, text, update
from sqlalchemy.exc import ProgrammingError

pytestmark = [pytest.mark.anyio, pytest.mark.req("FR-WS-052"), pytest.mark.req("T-STO-03")]

PLANTED_SENSITIVE = "dlp_Planted0Secret0Token0Value0x9Q2"
PLANTED_DATA = "Planted cell value: ACME Corp revenue 1,234,567"


@pytest.fixture
async def migrated(database: ScratchDatabase) -> ScratchDatabase:
    await migrate.upgrade(database.engine)
    return database


@pytest.fixture
def key(tmp_path: Path) -> service.CheckpointKey:
    path = tmp_path / "audit_checkpoint.key"
    path.write_bytes(os.urandom(32))
    path.chmod(0o400)
    return service.CheckpointKey.load(path)


def entry(name: str = "workspace.created", **overrides: object) -> Entry:
    workspace = uuid.uuid7()
    values: dict[str, object] = {
        "event": name,
        "actor": Actor.user(uuid.uuid7()),
        "auth": Auth.session(),
        "outcome": "success",
        "workspace_id": workspace,
        "object_type": "workspace",
        "object_id": workspace,
        "details": {},
        "source_addr": "10.1.2.3",
    }
    values.update(overrides)
    return Entry(**values)  # type: ignore[arg-type]  # the test's keyword arguments


async def write(database: ScratchDatabase, count: int) -> list[int]:
    sequence = []
    for _ in range(count):
        async with database.runtime().transaction() as connection:
            sequence.append(await service.record(connection, entry()))
    return sequence


async def verify(database: ScratchDatabase, key: service.CheckpointKey) -> service.Verification:
    async with database.runtime().transaction() as connection:
        return await service.verify(connection, key)


@pytest.mark.req("FR-WS-050")
async def test_an_action_and_its_entry_commit_together_or_not_at_all(
    migrated: ScratchDatabase,
) -> None:
    workspace = uuid.uuid7()
    with pytest.raises(RuntimeError):
        async with migrated.runtime().transaction() as connection:
            await connection.execute(insert(tables.workspace).values(id=workspace, name="Sales"))
            await service.record(connection, entry(workspace_id=workspace, object_id=workspace))
            raise RuntimeError("the action fails after its entry was written")
    with pytest.raises(AuditError):
        async with migrated.runtime().transaction() as connection:
            await connection.execute(insert(tables.workspace).values(id=workspace, name="Sales"))
            await service.record(connection, entry(details={"not_a_field": 1}))
    async with migrated.runtime().transaction() as connection:
        assert (await connection.execute(select(tables.workspace))).all() == []
        assert (await connection.execute(select(tables.audit_event))).all() == []


@pytest.mark.req("FR-WS-050")
async def test_a_refused_action_is_recorded_with_outcome_denied(migrated: ScratchDatabase) -> None:
    with pytest.raises(PermissionError):
        async with migrated.runtime().transaction() as connection:
            await service.record_refused(migrated.runtime(), entry(outcome="denied"))
            raise PermissionError("the action itself is refused and rolled back")
    async with migrated.runtime().transaction() as connection:
        rows = (await connection.execute(select(tables.audit_event.c.outcome))).scalars().all()
    assert rows == ["denied"]


async def test_entries_are_complete(migrated: ScratchDatabase, key: service.CheckpointKey) -> None:
    actor = uuid.uuid7()
    token = uuid.uuid7()
    async with migrated.runtime().transaction() as connection:
        seq = await service.record(
            connection, entry(actor=Actor.user(actor), auth=Auth.api_token(token))
        )
        row = (await connection.execute(select(tables.audit_event))).one()._mapping
    assert seq == 1
    assert row["actor_id"] == actor
    assert (row["actor_type"], row["auth"], row["auth_token_id"]) == ("user", "api_token", token)
    assert str(row["source_addr"]) == "10.1.2.3"
    assert row["time"].tzinfo is not None
    assert row["prev_hash"] == bytes(32)
    assert len(row["hash"]) == 32
    assert (await verify(migrated, key)).intact


@pytest.mark.parametrize(
    "column",
    [
        "time",
        "actor_id",
        "actor_type",
        "auth",
        "source_addr",
        "event",
        "object_type",
        "object_id",
        "workspace_id",
        "outcome",
        "correlation_id",
        "details",
        "prev_hash",
        "hash",
    ],
)
async def test_changing_any_field_of_an_entry_is_detected_at_its_sequence(
    migrated: ScratchDatabase, key: service.CheckpointKey, column: str
) -> None:
    await write(migrated, 5)
    changes = {
        "time": text("time + interval '1 second'"),
        "actor_id": uuid.uuid7(),
        "actor_type": "system",
        "auth": "service",
        "source_addr": "10.9.9.9",
        "event": "workspace.deleted",
        "object_type": "folder",
        "object_id": uuid.uuid7(),
        "workspace_id": uuid.uuid7(),
        "outcome": "error",
        "correlation_id": "0" * 31 + "1",
        "details": {"member_count": 3},
        "prev_hash": bytes(32),
        "hash": bytes(32),
    }
    # The database owner can change rows; the application's role cannot (criterion 5).
    async with migrated.transaction() as connection:
        await connection.execute(
            update(tables.audit_event)
            .where(tables.audit_event.c.seq == 3)
            .values({column: changes[column]})
        )
    result = await verify(migrated, key)
    assert not result.intact
    assert result.first_broken_seq == 3


async def test_removing_an_entry_is_detected(
    migrated: ScratchDatabase, key: service.CheckpointKey
) -> None:
    await write(migrated, 5)
    async with migrated.transaction() as connection:
        await connection.execute(delete(tables.audit_event).where(tables.audit_event.c.seq == 2))
    result = await verify(migrated, key)
    assert (result.intact, result.first_broken_seq) == (False, 3)


async def test_reordering_entries_is_detected(
    migrated: ScratchDatabase, key: service.CheckpointKey
) -> None:
    await write(migrated, 5)
    async with migrated.transaction() as connection:
        for seq, new in ((2, 100), (3, 2), (100, 3)):
            await connection.execute(
                update(tables.audit_event).where(tables.audit_event.c.seq == seq).values(seq=new)
            )
    result = await verify(migrated, key)
    assert (result.intact, result.first_broken_seq) == (False, 2)


async def test_inserting_a_forged_entry_is_detected(
    migrated: ScratchDatabase, key: service.CheckpointKey
) -> None:
    await write(migrated, 3)
    async with migrated.transaction() as connection:
        last = (
            await connection.execute(
                select(tables.audit_event).where(tables.audit_event.c.seq == 3)
            )
        ).one()
        forged = dict(last._mapping)
        forged.update(seq=4, prev_hash=last.hash, event="workspace.deleted")
        await connection.execute(insert(tables.audit_event).values(forged))
    result = await verify(migrated, key)
    assert (result.intact, result.first_broken_seq) == (False, 4)


async def test_removing_the_latest_entries_is_detected_against_the_last_checkpoint(
    migrated: ScratchDatabase, key: service.CheckpointKey
) -> None:
    await write(migrated, 4)
    async with migrated.runtime().transaction() as connection:
        assert await service.checkpoint(connection, key) == 4
    async with migrated.transaction() as connection:
        await connection.execute(delete(tables.audit_event).where(tables.audit_event.c.seq >= 3))
    result = await verify(migrated, key)
    assert not result.intact
    assert result.first_broken_seq == 3
    assert "checkpoint" in result.reason


async def test_a_forged_checkpoint_is_detected(
    migrated: ScratchDatabase, key: service.CheckpointKey, tmp_path: Path
) -> None:
    await write(migrated, 2)
    other_path = tmp_path / "other.key"
    other_path.write_bytes(os.urandom(32))
    other_path.chmod(0o400)
    async with migrated.runtime().transaction() as connection:
        await service.checkpoint(connection, service.CheckpointKey.load(other_path))
    result = await verify(migrated, key)
    assert not result.intact
    assert "checkpoint" in result.reason


async def test_an_intact_log_verifies_and_the_verification_is_recorded(
    migrated: ScratchDatabase, key: service.CheckpointKey
) -> None:
    await write(migrated, 3)
    async with migrated.runtime().transaction() as connection:
        await service.checkpoint(connection, key)
    async with migrated.runtime().transaction() as connection:
        result = await service.verify_and_record(connection, key, Actor.operator(), Auth.service())
    assert (result.intact, result.checked) == (True, 3)
    async with migrated.runtime().transaction() as connection:
        last = (
            await connection.execute(
                select(tables.audit_event).order_by(tables.audit_event.c.seq.desc()).limit(1)
            )
        ).one()
    assert (last.event, last.outcome, last.details) == (
        "audit.verified",
        "success",
        {"entry_count": 3, "checkpoint_count": 1},
    )
    assert (await verify(migrated, key)).intact


async def test_the_application_role_cannot_change_or_delete_entries(
    migrated: ScratchDatabase,
) -> None:
    await write(migrated, 1)
    for statement in (
        update(tables.audit_event).values(outcome="error"),
        delete(tables.audit_event),
        update(tables.audit_checkpoint).values(seq=0),
        delete(tables.audit_checkpoint),
    ):
        with pytest.raises(ProgrammingError, match="permission denied"):
            async with migrated.runtime().transaction() as connection:
                await connection.execute(statement)


@pytest.mark.req("FR-WS-050")
async def test_unregistered_events_and_fields_are_refused(migrated: ScratchDatabase) -> None:
    async with migrated.runtime().transaction() as connection:
        with pytest.raises(AuditError, match="not in the catalogue"):
            await service.record(connection, entry("workspace.renamed_by_accident"))
        with pytest.raises(AuditError, match=r"not allowed for workspace\.created"):
            await service.record(connection, entry(details={"name": "Sales"}))


@pytest.mark.req("FR-WS-051")
@pytest.mark.parametrize(
    "value",
    [
        PLANTED_SENSITIVE,
        PLANTED_DATA,
        "a" * 65,
        "SELECT 1",
        1.5e300,
        "0123456789abcdef0123456789abcdef",
        {"nested": 1},
    ],
)
async def test_values_that_look_like_secrets_or_data_are_refused(
    migrated: ScratchDatabase, value: object
) -> None:
    async with migrated.runtime().transaction() as connection:
        with pytest.raises(AuditError, match="identifiers, counts"):
            await service.record(
                connection, entry("workspace.member_added", details={"role": value})
            )


@pytest.mark.req("FR-WS-051")
async def test_no_entry_holds_a_planted_secret_or_data_value(migrated: ScratchDatabase) -> None:
    for value in (PLANTED_SENSITIVE, PLANTED_DATA):
        with pytest.raises(AuditError):
            async with migrated.runtime().transaction() as connection:
                await service.record(
                    connection, entry("workspace.member_added", details={"role": value})
                )
    async with migrated.runtime().transaction() as connection:
        await service.record(
            connection, entry("workspace.member_added", details={"role": "editor"})
        )
        rows = (await connection.execute(select(tables.audit_event))).all()
    dump = repr(rows)
    assert PLANTED_SENSITIVE not in dump
    assert PLANTED_DATA not in dump


async def test_concurrent_writers_make_one_unbroken_chain(
    migrated: ScratchDatabase, key: service.CheckpointKey
) -> None:
    async def one() -> int:
        async with migrated.runtime().transaction() as connection:
            seq = await service.record(connection, entry())
            await asyncio.sleep(0.01)  # hold the transaction open while others wait
            return seq

    results = await asyncio.gather(*(one() for _ in range(25)))
    assert sorted(results) == list(range(1, 26))
    assert (await verify(migrated, key)).intact


async def test_a_rolled_back_entry_leaves_no_gap(
    migrated: ScratchDatabase, key: service.CheckpointKey
) -> None:
    await write(migrated, 1)
    with pytest.raises(RuntimeError):
        async with migrated.runtime().transaction() as connection:
            await service.record(connection, entry())
            raise RuntimeError
    assert await write(migrated, 1) == [2]
    assert (await verify(migrated, key)).intact


async def test_checkpoints_are_recorded_daily_while_the_service_runs(
    migrated: ScratchDatabase, key: service.CheckpointKey
) -> None:
    await write(migrated, 2)
    task = asyncio.create_task(service.daily_checkpoints(migrated.runtime(), key, interval=0.05))
    await asyncio.sleep(0.02)
    await write(migrated, 1)
    await asyncio.sleep(0.1)
    task.cancel()
    async with migrated.runtime().transaction() as connection:
        marks = (await connection.execute(select(tables.audit_checkpoint.c.seq))).scalars().all()
    assert sorted(marks) == [2, 3]
    assert (await verify(migrated, key)).intact


async def test_a_failed_checkpoint_is_retried_at_the_next_interval(
    migrated: ScratchDatabase, key: service.CheckpointKey, monkeypatch: pytest.MonkeyPatch
) -> None:
    await write(migrated, 1)
    real = service.checkpoint
    calls: list[int] = []

    async def flaky(connection: object, used: service.CheckpointKey) -> int:
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("the database went away")
        return await real(connection, used)  # type: ignore[arg-type]  # forwarded unchanged

    monkeypatch.setattr(service, "checkpoint", flaky)
    task = asyncio.create_task(service.daily_checkpoints(migrated.runtime(), key, interval=0.03))
    await asyncio.sleep(0.1)
    task.cancel()
    async with migrated.runtime().transaction() as connection:
        marks = (await connection.execute(select(tables.audit_checkpoint.c.seq))).scalars().all()
    assert marks == [1]


async def test_a_checkpoint_of_an_empty_log_records_nothing(
    migrated: ScratchDatabase, key: service.CheckpointKey
) -> None:
    async with migrated.runtime().transaction() as connection:
        assert await service.checkpoint(connection, key) == 0
        assert (await connection.execute(select(tables.audit_checkpoint))).all() == []


async def test_a_checkpoint_that_disagrees_with_its_entry_is_detected(
    migrated: ScratchDatabase, key: service.CheckpointKey
) -> None:
    from datetime import UTC, datetime

    await write(migrated, 2)
    time = datetime(2026, 11, 17, tzinfo=UTC)
    wrong = bytes(range(32))
    # Authentic but naming another hash for entry 2: the entry was rewritten after the checkpoint.
    async with migrated.transaction() as connection:
        await connection.execute(
            insert(tables.audit_checkpoint).values(
                seq=2, hash=wrong, time=time, key_id=key.id, mac=key.mac(2, wrong, time)
            )
        )
    result = await verify(migrated, key)
    assert (result.intact, result.first_broken_seq) == (False, 2)
    assert "differs from its checkpoint" in result.reason
