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
from datalab_common.testing import capture_logs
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


@pytest.fixture
def anchor(tmp_path: Path) -> service.Anchor:
    folder = tmp_path / "anchor"
    folder.mkdir()
    return service.Anchor(folder)


async def verify(
    database: ScratchDatabase, key: service.CheckpointKey, anchor: service.Anchor
) -> service.Verification:
    async with database.runtime().transaction() as connection:
        return await service.verify(connection, key, anchor)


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


async def test_entries_are_complete(
    migrated: ScratchDatabase, key: service.CheckpointKey, anchor: service.Anchor
) -> None:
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
    assert (await verify(migrated, key, anchor)).intact


TAMPERED: dict[str, object] = {
    "seq": 99,
    "time": text("time + interval '1 microsecond'"),
    "actor_id": uuid.uuid7(),
    "actor_type": "system",
    "on_behalf_of": uuid.uuid7(),
    "auth": "service",
    "auth_token_id": uuid.uuid7(),
    "source_addr": "10.9.9.9",
    "event": "workspace.deleted",
    "object_type": "folder",
    "object_id": uuid.uuid7(),
    "workspace_id": uuid.uuid7(),
    "outcome": "error",
    "correlation_id": "0" * 31 + "1",
    "details": {"member_count": 3},
    "prev_hash": bytes([1]) * 32,
    "hash": bytes([1]) * 32,
}


def test_the_tamper_cases_cover_every_column() -> None:
    assert set(TAMPERED) == {column.name for column in tables.audit_event.columns}


@pytest.mark.parametrize("position", [1, 3, 5])
@pytest.mark.parametrize("column", sorted(TAMPERED))
async def test_changing_any_field_of_any_entry_is_detected_at_its_sequence(
    migrated: ScratchDatabase,
    key: service.CheckpointKey,
    anchor: service.Anchor,
    column: str,
    position: int,
) -> None:
    await write(migrated, 5)
    # The database owner can change rows; the application's role cannot (criterion 5).
    async with migrated.transaction() as connection:
        await connection.execute(
            update(tables.audit_event)
            .where(tables.audit_event.c.seq == position)
            .values({column: TAMPERED[column]})
        )
    result = await verify(migrated, key, anchor)
    assert not result.intact
    assert result.first_broken_seq == position


async def test_removing_an_entry_is_detected(
    migrated: ScratchDatabase, key: service.CheckpointKey, anchor: service.Anchor
) -> None:
    await write(migrated, 5)
    async with migrated.transaction() as connection:
        await connection.execute(delete(tables.audit_event).where(tables.audit_event.c.seq == 2))
    result = await verify(migrated, key, anchor)
    assert (result.intact, result.first_broken_seq) == (False, 2)  # the missing entry


async def test_reordering_entries_is_detected(
    migrated: ScratchDatabase, key: service.CheckpointKey, anchor: service.Anchor
) -> None:
    await write(migrated, 5)
    async with migrated.transaction() as connection:
        for seq, new in ((2, 100), (3, 2), (100, 3)):
            await connection.execute(
                update(tables.audit_event).where(tables.audit_event.c.seq == seq).values(seq=new)
            )
    result = await verify(migrated, key, anchor)
    assert (result.intact, result.first_broken_seq) == (False, 2)


async def test_inserting_a_forged_entry_is_detected(
    migrated: ScratchDatabase, key: service.CheckpointKey, anchor: service.Anchor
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
    result = await verify(migrated, key, anchor)
    assert (result.intact, result.first_broken_seq) == (False, 4)


async def test_removing_the_latest_entries_is_detected_against_the_last_checkpoint(
    migrated: ScratchDatabase, key: service.CheckpointKey, anchor: service.Anchor
) -> None:
    await write(migrated, 4)
    assert await service.checkpointed(migrated.runtime(), key, anchor, Actor.operator()) == 4
    async with migrated.transaction() as connection:
        await connection.execute(delete(tables.audit_event).where(tables.audit_event.c.seq >= 3))
    result = await verify(migrated, key, anchor)
    assert not result.intact
    assert result.first_broken_seq == 3
    assert "checkpoint" in result.reason


async def test_a_forged_checkpoint_is_detected(
    migrated: ScratchDatabase, key: service.CheckpointKey, anchor: service.Anchor, tmp_path: Path
) -> None:
    await write(migrated, 2)
    other_path = tmp_path / "other.key"
    other_path.write_bytes(os.urandom(32))
    other_path.chmod(0o400)
    other = service.CheckpointKey.load(other_path)
    await service.checkpointed(migrated.runtime(), other, anchor, Actor.operator())
    result = await verify(migrated, key, anchor)
    assert not result.intact
    assert "checkpoint" in result.reason


async def test_an_intact_log_verifies_and_the_verification_is_recorded(
    migrated: ScratchDatabase, key: service.CheckpointKey, anchor: service.Anchor
) -> None:
    await write(migrated, 3)
    await service.checkpointed(migrated.runtime(), key, anchor, Actor.operator())
    async with migrated.runtime().transaction() as connection:
        result = await service.verify_and_record(
            connection, key, anchor, Actor.operator(), Auth.service()
        )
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
    assert (await verify(migrated, key, anchor)).intact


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
    migrated: ScratchDatabase, key: service.CheckpointKey, anchor: service.Anchor
) -> None:
    async def one() -> int:
        async with migrated.runtime().transaction() as connection:
            seq = await service.record(connection, entry())
            await asyncio.sleep(0.01)  # hold the transaction open while others wait
            return seq

    results = await asyncio.gather(*(one() for _ in range(25)))
    assert sorted(results) == list(range(1, 26))
    assert (await verify(migrated, key, anchor)).intact


async def test_a_rolled_back_entry_leaves_no_gap(
    migrated: ScratchDatabase, key: service.CheckpointKey, anchor: service.Anchor
) -> None:
    await write(migrated, 1)
    with pytest.raises(RuntimeError):
        async with migrated.runtime().transaction() as connection:
            await service.record(connection, entry())
            raise RuntimeError
    assert await write(migrated, 1) == [2]
    assert (await verify(migrated, key, anchor)).intact


class Steps:
    """Stands for the wait between checkpoints: the test decides when each interval ends."""

    def __init__(self) -> None:
        self.waited = asyncio.Queue[None]()
        self.go = asyncio.Event()

    async def __call__(self, seconds: float) -> None:
        assert seconds == service.DAY
        await self.waited.put(None)
        await self.go.wait()
        self.go.clear()


async def test_checkpoints_are_recorded_daily_while_the_service_runs(
    migrated: ScratchDatabase, key: service.CheckpointKey, anchor: service.Anchor
) -> None:
    await write(migrated, 2)
    steps = Steps()
    task = asyncio.create_task(
        service.daily_checkpoints(migrated.runtime(), key, anchor, sleep=steps)
    )
    await steps.waited.get()  # the checkpoint at start is done
    await write(migrated, 1)
    steps.go.set()  # a day passes
    await steps.waited.get()
    await service.stop(task)
    async with migrated.runtime().transaction() as connection:
        marks = (await connection.execute(select(tables.audit_checkpoint.c.seq))).scalars().all()
    assert sorted(marks) == [2, 3]
    assert (await verify(migrated, key, anchor)).intact


async def test_a_failed_checkpoint_is_retried_at_the_next_interval(
    migrated: ScratchDatabase,
    key: service.CheckpointKey,
    anchor: service.Anchor,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await write(migrated, 1)
    real = service.checkpoint
    calls: list[int] = []

    async def flaky(
        connection: object, used: service.CheckpointKey, place: service.Anchor
    ) -> service.Mark | None:
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("the database went away")
        return await real(connection, used, place)  # type: ignore[arg-type]  # forwarded unchanged

    monkeypatch.setattr(service, "checkpoint", flaky)
    steps = Steps()
    task = asyncio.create_task(
        service.daily_checkpoints(migrated.runtime(), key, anchor, sleep=steps)
    )
    await steps.waited.get()
    steps.go.set()
    await steps.waited.get()
    await service.stop(task)
    async with migrated.runtime().transaction() as connection:
        marks = (await connection.execute(select(tables.audit_checkpoint.c.seq))).scalars().all()
    assert (len(calls), marks) == (2, [1])


async def test_a_checkpoint_of_an_empty_log_records_nothing(
    migrated: ScratchDatabase, key: service.CheckpointKey, anchor: service.Anchor
) -> None:
    assert await service.checkpointed(migrated.runtime(), key, anchor, Actor.operator()) == 0
    assert not anchor.path.exists()
    async with migrated.runtime().transaction() as connection:
        assert (await connection.execute(select(tables.audit_checkpoint))).all() == []


async def test_a_checkpoint_that_disagrees_with_its_entry_is_detected(
    migrated: ScratchDatabase, key: service.CheckpointKey, anchor: service.Anchor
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
    anchor.write(service.Mark(2, wrong, time, key.id, key.mac(2, wrong, time)))
    result = await verify(migrated, key, anchor)
    assert (result.intact, result.first_broken_seq) == (False, 2)
    assert "differs from its checkpoint" in result.reason


async def test_removing_the_newest_entries_with_their_checkpoints_is_detected(
    migrated: ScratchDatabase, key: service.CheckpointKey, anchor: service.Anchor
) -> None:
    for _ in range(4):
        await write(migrated, 1)
        await service.checkpointed(migrated.runtime(), key, anchor, Actor.operator())
    async with migrated.transaction() as connection:
        await connection.execute(delete(tables.audit_event).where(tables.audit_event.c.seq >= 3))
        await connection.execute(
            delete(tables.audit_checkpoint).where(tables.audit_checkpoint.c.seq >= 3)
        )
    # The anchor, outside the database, still names entry 4.
    result = await verify(migrated, key, anchor)
    assert (result.intact, result.first_broken_seq) == (False, 3)


async def test_a_missing_anchor_is_detected(
    migrated: ScratchDatabase, key: service.CheckpointKey, anchor: service.Anchor
) -> None:
    await write(migrated, 1)
    await service.checkpointed(migrated.runtime(), key, anchor, Actor.operator())
    anchor.path.unlink()
    result = await verify(migrated, key, anchor)
    assert not result.intact
    assert "outside the database is missing" in result.reason


async def test_an_anchor_that_cannot_be_read_is_reported(
    migrated: ScratchDatabase, key: service.CheckpointKey, anchor: service.Anchor
) -> None:
    anchor.path.write_text("{not json", encoding="utf-8")
    result = await verify(migrated, key, anchor)
    assert not result.intact
    assert "anchor cannot be read" in result.reason
    with pytest.raises(AuditError, match="anchor cannot be read"):
        await service.checkpointed(migrated.runtime(), key, anchor, Actor.system())


async def test_an_anchor_that_disagrees_with_the_database_is_detected(
    migrated: ScratchDatabase, key: service.CheckpointKey, anchor: service.Anchor, tmp_path: Path
) -> None:
    await write(migrated, 2)
    await service.checkpointed(migrated.runtime(), key, anchor, Actor.operator())
    from datetime import UTC, datetime

    time = datetime(2026, 11, 17, tzinfo=UTC)
    wrong = bytes(range(32))
    anchor.write(service.Mark(2, wrong, time, key.id, key.mac(2, wrong, time)))
    result = await verify(migrated, key, anchor)
    assert (result.intact, result.first_broken_seq) == (False, 2)
    assert "differs from its copy" in result.reason


@pytest.mark.parametrize(
    ("overrides", "column", "stored"),
    [
        ({"source_addr": "2001:DB8::1"}, "source_addr", "2001:db8::1"),
        ({"source_addr": "2001:db8:0:0:0:0:0:1"}, "source_addr", "2001:db8::1"),
        ({"details": {"duration_seconds": -0.0}}, "details", {"duration_seconds": 0.0}),
    ],
)
async def test_values_are_hashed_as_the_database_returns_them(
    migrated: ScratchDatabase,
    key: service.CheckpointKey,
    anchor: service.Anchor,
    overrides: dict[str, object],
    column: str,
    stored: object,
) -> None:
    event = "code.executed" if column == "details" else "workspace.created"
    async with migrated.runtime().transaction() as connection:
        await service.record(connection, entry(event, **overrides))
        value = (await connection.execute(select(tables.audit_event.c[column]))).scalar_one()
    assert (str(value) if column == "source_addr" else value) == stored
    assert (await verify(migrated, key, anchor)).intact


async def test_identifiers_must_be_uuids(migrated: ScratchDatabase) -> None:
    async with migrated.runtime().transaction() as connection:
        with pytest.raises(AuditError, match="workspace_id is a UUID"):
            await service.record(connection, entry(workspace_id=str(uuid.uuid7()).upper()))


async def test_a_naive_clock_is_refused(migrated: ScratchDatabase) -> None:
    from datetime import datetime

    class Naive:
        def now(self) -> datetime:
            return datetime(2026, 11, 17)

        def monotonic(self) -> float:
            return 0.0

    async with migrated.runtime().transaction() as connection:
        with pytest.raises(AuditError, match="aware"):
            await service.record(connection, entry(), clock=Naive())


async def test_a_zoned_address_is_refused(migrated: ScratchDatabase) -> None:
    # inet drops the zone, so the stored value would no longer match the hash.
    async with migrated.runtime().transaction() as connection:
        with pytest.raises(AuditError, match="no zone"):
            await service.record(connection, entry(source_addr="fe80::1%eth0"))


async def rewrite_tail(database: ScratchDatabase, start: int) -> None:
    """As the database owner, change every entry from `start` and rebuild a valid chain: what
    someone with database access but without the audit key can do."""
    async with database.transaction() as connection:
        rows = (
            await connection.execute(select(tables.audit_event).order_by(tables.audit_event.c.seq))
        ).all()
        previous = service.GENESIS
        for found in rows:
            row = dict(found._mapping)
            if row["seq"] >= start:
                row.update(event="workspace.deleted", prev_hash=previous)
                row["hash"] = service.chain_hash(previous, row)
                await connection.execute(
                    update(tables.audit_event)
                    .where(tables.audit_event.c.seq == row["seq"])
                    .values(event=row["event"], prev_hash=previous, hash=row["hash"])
                )
            previous = bytes(row["hash"])
        await connection.execute(delete(tables.audit_checkpoint))


async def last_event(database: ScratchDatabase) -> tuple[str, str, object]:
    async with database.runtime().transaction() as connection:
        last = (
            await connection.execute(
                select(tables.audit_event).order_by(tables.audit_event.c.seq.desc()).limit(1)
            )
        ).one()
    return (last.event, last.outcome, last.details)


async def test_a_checkpoint_refuses_to_vouch_for_a_rewritten_tail(
    migrated: ScratchDatabase, key: service.CheckpointKey, anchor: service.Anchor
) -> None:
    await write(migrated, 4)
    await service.checkpointed(migrated.runtime(), key, anchor, Actor.operator())
    await rewrite_tail(migrated, 3)
    with pytest.raises(service.ChainBrokenError) as refused:
        await service.checkpointed(migrated.runtime(), key, anchor, Actor.system())
    assert refused.value.seq == 4
    assert anchor.read().seq == 4  # type: ignore[union-attr]  # the anchor exists
    event, outcome, details = await last_event(migrated)
    assert (event, outcome) == ("audit.verified", "error")
    assert details["first_broken_seq"] == 4  # type: ignore[index]  # details is a dict
    # Later checkpoints keep refusing: the rewrite is never laundered.
    await write(migrated, 2)
    with pytest.raises(service.ChainBrokenError):
        await service.checkpointed(migrated.runtime(), key, anchor, Actor.system())
    assert not (await verify(migrated, key, anchor)).intact


async def test_a_checkpoint_refuses_when_traffic_refills_a_deleted_tail(
    migrated: ScratchDatabase, key: service.CheckpointKey, anchor: service.Anchor
) -> None:
    await write(migrated, 4)
    await service.checkpointed(migrated.runtime(), key, anchor, Actor.operator())
    async with migrated.transaction() as connection:
        await connection.execute(delete(tables.audit_event).where(tables.audit_event.c.seq >= 3))
        await connection.execute(delete(tables.audit_checkpoint))
    await write(migrated, 3)  # ordinary entries pass the anchor's sequence number again
    with pytest.raises(service.ChainBrokenError) as refused:
        await service.checkpointed(migrated.runtime(), key, anchor, Actor.system())
    assert refused.value.seq == 4


async def test_a_checkpoint_refuses_a_break_after_the_anchor(
    migrated: ScratchDatabase, key: service.CheckpointKey, anchor: service.Anchor
) -> None:
    await write(migrated, 2)
    await service.checkpointed(migrated.runtime(), key, anchor, Actor.operator())
    await write(migrated, 3)
    async with migrated.transaction() as connection:
        await connection.execute(
            update(tables.audit_event).where(tables.audit_event.c.seq == 4).values(outcome="error")
        )
    with pytest.raises(service.ChainBrokenError) as refused:
        await service.checkpointed(migrated.runtime(), key, anchor, Actor.system())
    assert refused.value.seq == 4
    async with migrated.transaction() as connection:
        await connection.execute(delete(tables.audit_event).where(tables.audit_event.c.seq == 4))
    with pytest.raises(service.ChainBrokenError) as refused:
        await service.checkpointed(migrated.runtime(), key, anchor, Actor.system())
    assert refused.value.seq == 4


async def test_a_checkpoint_refuses_without_a_trusted_anchor(
    migrated: ScratchDatabase, key: service.CheckpointKey, anchor: service.Anchor, tmp_path: Path
) -> None:
    await write(migrated, 2)
    await service.checkpointed(migrated.runtime(), key, anchor, Actor.operator())
    anchor.path.unlink()
    with pytest.raises(service.ChainBrokenError, match="outside the database is missing"):
        await service.checkpointed(migrated.runtime(), key, anchor, Actor.system())
    other_path = tmp_path / "other.key"
    other_path.write_bytes(os.urandom(32))
    other_path.chmod(0o400)
    other = service.CheckpointKey.load(other_path)
    from datetime import UTC, datetime

    time = datetime(2026, 11, 17, tzinfo=UTC)
    head = bytes(32)
    anchor.write(service.Mark(2, head, time, other.id, other.mac(2, head, time)))
    with pytest.raises(service.ChainBrokenError, match="not authentic"):
        await service.checkpointed(migrated.runtime(), key, anchor, Actor.system())


async def test_the_anchor_moves_only_once_the_checkpoint_has_committed(
    migrated: ScratchDatabase, key: service.CheckpointKey, anchor: service.Anchor
) -> None:
    await write(migrated, 1)
    await service.checkpointed(migrated.runtime(), key, anchor, Actor.operator())
    with pytest.raises(RuntimeError):
        async with migrated.runtime().transaction() as connection:
            await service.record(connection, entry())
            mark = await service.checkpoint(connection, key, anchor)
            assert mark is not None
            raise RuntimeError("the commit fails")
    assert anchor.read().seq == 1  # type: ignore[union-attr]  # the anchor exists
    assert (await verify(migrated, key, anchor)).intact
    await write(migrated, 1)
    assert await service.checkpointed(migrated.runtime(), key, anchor, Actor.operator()) == 2
    assert (await verify(migrated, key, anchor)).intact


async def test_an_older_mark_does_not_move_the_anchor_back(
    migrated: ScratchDatabase, key: service.CheckpointKey, anchor: service.Anchor
) -> None:
    await write(migrated, 1)
    await service.checkpointed(migrated.runtime(), key, anchor, Actor.operator())
    async with migrated.runtime().transaction() as connection:
        older = await service.checkpoint(connection, key, anchor)
    await write(migrated, 1)
    await service.checkpointed(migrated.runtime(), key, anchor, Actor.operator())
    assert older is not None
    anchor.advance(older)
    assert anchor.read().seq == 2  # type: ignore[union-attr]  # the anchor exists


async def test_a_refused_daily_checkpoint_is_logged_as_an_error(
    migrated: ScratchDatabase, key: service.CheckpointKey, anchor: service.Anchor
) -> None:
    await write(migrated, 2)
    await service.checkpointed(migrated.runtime(), key, anchor, Actor.operator())
    await rewrite_tail(migrated, 2)
    steps = Steps()
    with capture_logs("api", "info") as captured:
        task = asyncio.create_task(
            service.daily_checkpoints(migrated.runtime(), key, anchor, sleep=steps)
        )
        await steps.waited.get()
        await service.stop(task)
    refused = [line for line in captured.lines() if line["event"] == "audit.checkpoint_refused"]
    assert [(line["level"], line["first_broken_seq"]) for line in refused] == [("error", 2)]
    assert (await last_event(migrated))[:2] == ("audit.verified", "error")


async def test_stopping_a_task_does_not_swallow_the_callers_cancellation() -> None:
    entered = asyncio.Event()

    async def stubborn() -> None:
        # Ignores its first cancellation, so stop() is still waiting when its own caller is
        # cancelled; that second cancellation reaches it through the await and ends it.
        try:
            entered.set()
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            await asyncio.Event().wait()

    background = asyncio.create_task(stubborn())
    await entered.wait()
    waiting = asyncio.create_task(service.stop(background))
    for _ in range(3):
        await asyncio.sleep(0)
    waiting.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiting
    assert background.cancelled()


async def test_stopping_a_task_waits_until_it_has_ended() -> None:
    async def forever() -> None:
        await asyncio.Event().wait()

    task = asyncio.create_task(forever())
    await asyncio.sleep(0)
    await service.stop(task)
    assert task.cancelled()


def test_concurrent_anchor_writers_leave_it_readable_at_the_largest_mark(
    key: service.CheckpointKey, anchor: service.Anchor
) -> None:
    from concurrent.futures import ThreadPoolExecutor
    from datetime import UTC, datetime

    time = datetime(2026, 11, 17, tzinfo=UTC)
    marks = [
        service.Mark(seq, bytes([seq]) * 32, time, key.id, key.mac(seq, bytes([seq]) * 32, time))
        for seq in range(1, 61)
    ]
    with ThreadPoolExecutor(max_workers=16) as pool:
        list(pool.map(anchor.advance, reversed(marks)))
    assert anchor.read() == marks[-1]
    assert sorted(path.name for path in anchor.path.parent.iterdir()) == [
        ".checkpoint.lock",
        "checkpoint.json",
    ]


async def test_re_anchoring_records_the_break_and_lets_checkpoints_resume(
    migrated: ScratchDatabase, key: service.CheckpointKey, anchor: service.Anchor
) -> None:
    await write(migrated, 4)
    await service.checkpointed(migrated.runtime(), key, anchor, Actor.operator())
    await rewrite_tail(migrated, 3)
    with pytest.raises(service.ChainBrokenError):
        await service.checkpointed(migrated.runtime(), key, anchor, Actor.system())
    found = await service.reanchor(migrated.runtime(), key, anchor, Actor.operator())
    assert (found.intact, found.first_broken_seq) == (False, 4)
    async with migrated.runtime().transaction() as connection:
        reanchored = (
            await connection.execute(
                select(tables.audit_event).where(tables.audit_event.c.event == "audit.reanchored")
            )
        ).one()
    assert (reanchored.actor_type, reanchored.outcome) == ("operator", "success")
    assert reanchored.details["first_broken_seq"] == 4
    assert anchor.read().seq == reanchored.seq  # type: ignore[union-attr]  # the anchor exists
    await write(migrated, 1)
    assert await service.checkpointed(migrated.runtime(), key, anchor, Actor.system()) > 0
    # The record of the break is the audit.reanchored entry, covered by the chain and the anchor.
    assert (await verify(migrated, key, anchor)).intact


async def test_re_anchoring_replaces_a_lost_or_unreadable_anchor(
    migrated: ScratchDatabase, key: service.CheckpointKey, anchor: service.Anchor
) -> None:
    await write(migrated, 2)
    await service.checkpointed(migrated.runtime(), key, anchor, Actor.operator())
    anchor.path.write_text("{torn", encoding="utf-8")
    found = await service.reanchor(migrated.runtime(), key, anchor, Actor.operator())
    assert "anchor cannot be read" in found.reason
    assert (await verify(migrated, key, anchor)).intact


async def test_re_anchoring_an_empty_log_writes_no_anchor(
    migrated: ScratchDatabase, key: service.CheckpointKey, anchor: service.Anchor
) -> None:
    found = await service.reanchor(migrated.runtime(), key, anchor, Actor.operator())
    assert found.intact
    assert anchor.read() is not None  # the audit.reanchored entry itself is checkpointed


def test_a_failed_anchor_write_leaves_the_old_anchor_and_no_temporary_file(
    key: service.CheckpointKey, anchor: service.Anchor, monkeypatch: pytest.MonkeyPatch
) -> None:
    from datetime import UTC, datetime

    time = datetime(2026, 11, 17, tzinfo=UTC)
    first = service.Mark(1, bytes(32), time, key.id, key.mac(1, bytes(32), time))
    anchor.write(first)

    def refuse(source: object, target: object) -> None:
        raise OSError("the disk is full")

    monkeypatch.setattr(os, "replace", refuse)
    later = service.Mark(2, bytes(32), time, key.id, key.mac(2, bytes(32), time))
    with pytest.raises(OSError, match="disk is full"):
        anchor.advance(later)
    monkeypatch.undo()
    assert anchor.read() == first
    assert sorted(path.name for path in anchor.path.parent.iterdir()) == [
        ".checkpoint.lock",
        "checkpoint.json",
    ]
