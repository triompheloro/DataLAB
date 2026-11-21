# SPDX-License-Identifier: AGPL-3.0-or-later
"""The secrets envelope on the metadata database (WP-M1-09, criteria 1, 2, 4 and 5)."""

import os
import uuid
from pathlib import Path

import pytest
from datalab_api.db import encryption, migrate, tables
from datalab_common import envelope
from datalab_common.config import SecretValue
from datalab_common.envelope import DecryptionError, Envelope, MasterKeys, Scope
from datalab_common.testing_postgres import ScratchDatabase
from sqlalchemy import delete, func, insert, select
from sqlalchemy.ext.asyncio import AsyncConnection

pytestmark = [pytest.mark.anyio, pytest.mark.req("NFR-SEC-002")]
PLANTED = "Planted-Workspace-Secret-6620"


async def in_scope(connection: AsyncConnection, workspace: uuid.UUID) -> None:
    """Secrets are reached in the scope of their workspace, as authz sets it (row-level
    security, migration 0007)."""
    await connection.execute(select(func.set_config("datalab.workspaces", str(workspace), True)))


def master_folder(folder: Path, *keys: str, current: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for key in keys:
        path = folder / f"{key}.key"
        if not path.exists():
            path.write_bytes(os.urandom(32))
            path.chmod(0o400)
    (folder / "current").write_text(current, encoding="utf-8")
    return folder


async def store_secret(
    database: ScratchDatabase, masters: MasterKeys
) -> tuple[uuid.UUID, uuid.UUID, bytes]:
    workspace, record = uuid.uuid7(), uuid.uuid7()
    async with database.runtime().transaction() as connection:
        await connection.execute(insert(tables.workspace).values(id=workspace, name="Sales"))
        await in_scope(connection, workspace)
        sealed = await Envelope(masters, encryption.DatabaseKeys(connection)).encrypt(
            Scope(workspace), "value_enc", record, SecretValue(PLANTED)
        )
        await connection.execute(
            insert(tables.secret).values(
                id=record, workspace_id=workspace, name="warehouse", value_enc=sealed
            )
        )
    return workspace, record, sealed


async def read_secret(
    database: ScratchDatabase, masters: MasterKeys, workspace: uuid.UUID, record: uuid.UUID
) -> str:
    async with database.runtime().transaction() as connection:
        await in_scope(connection, workspace)
        sealed = (
            await connection.execute(
                select(tables.secret.c.value_enc).where(tables.secret.c.id == record)
            )
        ).scalar_one()
        value = await Envelope(masters, encryption.DatabaseKeys(connection)).decrypt(
            Scope(workspace), "value_enc", record, sealed
        )
    return value.reveal()


@pytest.fixture
async def migrated(database: ScratchDatabase) -> ScratchDatabase:
    await migrate.upgrade(database.engine)
    return database


@pytest.mark.req("T-STO-06")
async def test_a_stored_secret_is_not_in_a_dump_of_the_database(
    migrated: ScratchDatabase, tmp_path: Path
) -> None:
    masters = MasterKeys.load(master_folder(tmp_path, "a" * 32, current="a" * 32))
    workspace, record, _ = await store_secret(migrated, masters)
    parts: list[bytes] = []
    async with migrated.transaction() as connection:
        for table in (tables.secret, tables.encryption_key):
            for row in (await connection.execute(select(table))).all():
                parts.extend(
                    bytes(value) if isinstance(value, bytes | memoryview) else str(value).encode()
                    for value in row
                )
    dump = b"".join(parts)
    assert PLANTED.encode() not in dump
    assert await read_secret(migrated, masters, workspace, record) == PLANTED


async def test_a_ciphertext_copied_to_another_workspace_row_fails(
    migrated: ScratchDatabase, tmp_path: Path
) -> None:
    masters = MasterKeys.load(master_folder(tmp_path, "a" * 32, current="a" * 32))
    _, _, sealed = await store_secret(migrated, masters)
    other_workspace, other_record, _ = await store_secret(migrated, masters)
    async with migrated.runtime().transaction() as connection:
        await in_scope(connection, other_workspace)
        await connection.execute(
            tables.secret.update()
            .where(tables.secret.c.id == other_record)
            .values(value_enc=sealed)
        )
    with pytest.raises(DecryptionError):
        await read_secret(migrated, masters, other_workspace, other_record)


async def test_rewrapping_moves_every_key_in_one_transaction_and_is_idempotent(
    migrated: ScratchDatabase, tmp_path: Path
) -> None:
    old, new = "a" * 32, "b" * 32
    masters = MasterKeys.load(master_folder(tmp_path, old, current=old))
    stored = [await store_secret(migrated, masters) for _ in range(3)]
    rotated = MasterKeys.load(master_folder(tmp_path, old, new, current=new))
    async with migrated.runtime().transaction() as connection:
        assert await encryption.rewrap_all(connection, rotated) == 3
    async with migrated.runtime().transaction() as connection:
        assert await encryption.rewrap_all(connection, rotated) == 0
        used = set(
            (await connection.execute(select(tables.encryption_key.c.master_key_id))).scalars()
        )
    assert used == {new}
    (tmp_path / f"{old}.key").unlink()
    only_new = MasterKeys.load(tmp_path)
    for workspace, record, _ in stored:
        assert await read_secret(migrated, only_new, workspace, record) == PLANTED


async def test_an_interrupted_rewrap_changes_nothing_and_can_run_again(
    migrated: ScratchDatabase, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    old, new = "a" * 32, "b" * 32
    masters = MasterKeys.load(master_folder(tmp_path, old, current=old))
    stored = [await store_secret(migrated, masters) for _ in range(3)]
    rotated = MasterKeys.load(master_folder(tmp_path, old, new, current=new))
    real = envelope.rewrap
    calls = iter(range(10))

    def failing(wrapped: object, keys: MasterKeys) -> object:
        if next(calls) == 1:
            raise RuntimeError("stopped in the middle")
        return real(wrapped, keys)  # type: ignore[arg-type]  # forwarded unchanged

    monkeypatch.setattr(encryption, "rewrap", failing)
    with pytest.raises(RuntimeError):
        async with migrated.runtime().transaction() as connection:
            await encryption.rewrap_all(connection, rotated)
    async with migrated.runtime().transaction() as connection:
        used = set(
            (await connection.execute(select(tables.encryption_key.c.master_key_id))).scalars()
        )
    assert used == {old}
    monkeypatch.setattr(encryption, "rewrap", real)
    async with migrated.runtime().transaction() as connection:
        assert await encryption.rewrap_all(connection, rotated) == 3
    for workspace, record, _ in stored:
        assert await read_secret(migrated, rotated, workspace, record) == PLANTED


async def test_deleting_a_workspace_deletes_its_keys(
    migrated: ScratchDatabase, tmp_path: Path
) -> None:
    masters = MasterKeys.load(master_folder(tmp_path, "a" * 32, current="a" * 32))
    workspace, _, _ = await store_secret(migrated, masters)
    async with migrated.runtime().transaction() as connection:
        await connection.execute(delete(tables.workspace).where(tables.workspace.c.id == workspace))
        remaining = (
            await connection.execute(
                select(tables.encryption_key).where(
                    tables.encryption_key.c.workspace_id == workspace
                )
            )
        ).all()
    assert remaining == []


async def test_the_platform_has_its_own_key(migrated: ScratchDatabase, tmp_path: Path) -> None:
    masters = MasterKeys.load(master_folder(tmp_path, "a" * 32, current="a" * 32))
    record = uuid.uuid7()
    async with migrated.runtime().transaction() as connection:
        sealer = Envelope(masters, encryption.DatabaseKeys(connection))
        sealed = await sealer.encrypt(
            Scope(None), "smtp_password_enc", record, SecretValue(PLANTED)
        )
        again = await sealer.encrypt(Scope(None), "smtp_password_enc", record, SecretValue("x"))
        value = await sealer.decrypt(Scope(None), "smtp_password_enc", record, sealed)
        keys = (await connection.execute(select(tables.encryption_key))).all()
    assert value.reveal() == PLANTED
    assert len(keys) == 1
    assert again != sealed


async def test_two_transactions_storing_a_scope_first_secret_share_one_key(
    migrated: ScratchDatabase, tmp_path: Path
) -> None:
    import asyncio

    masters = MasterKeys.load(master_folder(tmp_path, "a" * 32, current="a" * 32))
    workspace = uuid.uuid7()
    async with migrated.runtime().transaction() as connection:
        await connection.execute(insert(tables.workspace).values(id=workspace, name="Sales"))

    async def store(value: str) -> bytes:
        async with migrated.runtime().transaction() as connection:
            sealer = Envelope(masters, encryption.DatabaseKeys(connection))
            sealed = await sealer.encrypt(
                Scope(workspace), "value_enc", uuid.uuid7(), SecretValue(value)
            )
            await asyncio.sleep(0.05)
            return sealed

    first, second = await asyncio.gather(store("one"), store("two"))
    async with migrated.runtime().transaction() as connection:
        keys = (await connection.execute(select(tables.encryption_key))).all()
    assert len(keys) == 1
    assert envelope.read_header(first).key_id == envelope.read_header(second).key_id


async def test_keys_left_under_another_master_key_are_counted(
    migrated: ScratchDatabase, tmp_path: Path
) -> None:
    masters = MasterKeys.load(master_folder(tmp_path, "a" * 32, current="a" * 32))
    await store_secret(migrated, masters)
    async with migrated.runtime().transaction() as connection:
        assert await encryption.count_not_under(connection, "a" * 32) == 0
        assert await encryption.count_not_under(connection, "b" * 32) == 1
