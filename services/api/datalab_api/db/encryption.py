# SPDX-License-Identifier: AGPL-3.0-or-later
"""The envelope's data keys in the metadata database (secrets-and-crypto.md, "Key hierarchy").

`DatabaseKeys` is the envelope's key store on the `encryption_key` table. `rewrap_all` re-wraps
every data key under one master key in a single transaction: run again, it changes nothing, so
an interrupted master key rotation can always be resumed.
"""

import uuid
from collections.abc import Sequence
from typing import Any, Final

from datalab_common.envelope import MasterKeys, Scope, WrappedKey, rewrap
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncConnection

from datalab_api.db.tables import encryption_key

COLUMNS: Final = (
    encryption_key.c.key_id,
    encryption_key.c.version,
    encryption_key.c.workspace_id,
    encryption_key.c.master_key_id,
    encryption_key.c.wrapped,
)


def _row(row: Sequence[Any]) -> WrappedKey:
    key_id, version, workspace_id, master_key_id, wrapped = row
    return WrappedKey(key_id, version, Scope(workspace_id), master_key_id, wrapped)


class DatabaseKeys:
    """The key store of the envelope, inside the caller's transaction."""

    def __init__(self, connection: AsyncConnection) -> None:
        self.connection = connection

    async def current(self, scope: Scope) -> WrappedKey | None:
        query = (
            select(*COLUMNS)
            .where(
                encryption_key.c.workspace_id.is_(None)
                if scope.workspace_id is None
                else encryption_key.c.workspace_id == scope.workspace_id
            )
            .where(encryption_key.c.retired_at.is_(None))
            .order_by(encryption_key.c.version.desc())
            .limit(1)
        )
        row = (await self.connection.execute(query)).first()
        return _row(row) if row is not None else None

    async def find(self, key_id: uuid.UUID, version: int) -> WrappedKey | None:
        query = select(*COLUMNS).where(
            encryption_key.c.key_id == key_id, encryption_key.c.version == version
        )
        row = (await self.connection.execute(query)).first()
        return _row(row) if row is not None else None

    async def add(self, wrapped: WrappedKey) -> None:
        """Store a new data key, unless another transaction stored this scope's version first:
        the envelope then reads the one that was stored."""
        await self.connection.execute(
            insert(encryption_key)
            .on_conflict_do_nothing(constraint="uq_encryption_key_workspace_id_version")
            .values(
                key_id=wrapped.key_id,
                version=wrapped.version,
                workspace_id=wrapped.scope.workspace_id,
                master_key_id=wrapped.master_key_id,
                wrapped=wrapped.blob,
            )
        )


async def rewrap_all(connection: AsyncConnection, masters: MasterKeys) -> int:
    """Re-wrap every data key not yet under the current master key; return how many changed.
    The caller's transaction makes it all or nothing."""
    query = (
        select(*COLUMNS)
        .where(encryption_key.c.master_key_id != masters.current.id)
        .with_for_update()
    )
    changed = 0
    for row in (await connection.execute(query)).all():
        moved = rewrap(_row(row), masters)
        await connection.execute(
            update(encryption_key)
            .where(
                encryption_key.c.key_id == moved.key_id, encryption_key.c.version == moved.version
            )
            .values(master_key_id=moved.master_key_id, wrapped=moved.blob)
        )
        changed += 1
    return changed


async def count_not_under(connection: AsyncConnection, master_key_id: str) -> int:
    """How many data keys are wrapped by another master key than `master_key_id`."""
    query = select(func.count()).where(encryption_key.c.master_key_id != master_key_id)
    return int((await connection.execute(query)).scalar_one())
