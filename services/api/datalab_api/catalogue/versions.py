# SPDX-License-Identifier: AGPL-3.0-or-later
"""The metadata side of the extract store (WP-M2-02; query-engine.md, "Extracts").

FR-PREP-063 (atomic switch) and FR-PREP-067 (retention and pins).

`ExtractVersions` is the registry the extract store (`datalab_query.extracts`) calls:

- `switch` records a new version and makes it current in one transaction, after the store has put
  the version's folder in place under the same lock. Readers ask `current` and so see the old
  version until the commit and the new one after, never a part of it.
- The dataset row is the lock of every change of a dataset's versions (`SELECT … FOR UPDATE`):
  switches, pins, removals and sweeps of one dataset happen one after the other. The audit
  chain's lock is always taken after it, never before.
- A version a newer one replaces expires after the retention period, unless a run pinned it
  (FR-PREP-067); the current version never expires and is never removed.

Everything here is a task of the platform with no caller, as the recycle bin's purge is: it runs
in the scope of every workspace and its audit entries have the system as actor.
"""

import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from datalab_common.clock import Clock
from datalab_common.database import Database
from datalab_common.errors import ConflictError, NotFoundError
from sqlalchemy import func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from datalab_api.audit import service as audit
from datalab_api.audit.schemas import Actor, Auth, Entry
from datalab_api.authz import service as authz
from datalab_api.db.tables import dataset, dataset_version, object_


@dataclass(frozen=True)
class VersionInfo:
    """A version as `GET /datasets/{id}/versions` lists it (the endpoint is WP-M2-17)."""

    number: int
    created_at: datetime
    row_count: int
    bytes: int
    current: bool
    pinned: bool
    expires_at: datetime | None
    schema: list[dict[str, str]]
    statistics: dict[str, Any]


class ExtractVersions:
    def __init__(
        self,
        database: Database,
        clock: Clock,
        retention: timedelta,
        *,
        actor: Actor | None = None,
        auth: Auth | None = None,
    ) -> None:
        if retention < timedelta(0):
            raise ValueError("the retention period is not negative")
        self._database = database
        self._clock = clock
        self._retention = retention
        self._actor = actor or Actor.system()
        self._auth = auth or Auth.service()

    async def _lock(self, connection: AsyncConnection, dataset_id: uuid.UUID) -> Any:
        """Open the scope of the task, take the dataset's lock and return its row."""
        await authz.scope_system(connection)
        row = (
            await connection.execute(
                select(dataset.c.current_version_id, object_.c.workspace_id)
                .join(object_, object_.c.id == dataset.c.id)
                .where(dataset.c.id == dataset_id)
                .with_for_update(of=dataset)
            )
        ).first()
        if row is None:
            raise NotFoundError("the dataset does not exist")
        return row

    async def _number(
        self, connection: AsyncConnection, version_id: uuid.UUID | None
    ) -> int | None:
        if version_id is None:
            return None
        number = (
            await connection.execute(
                select(dataset_version.c.number).where(dataset_version.c.id == version_id)
            )
        ).scalar_one()
        return int(number)

    async def current(self, dataset_id: uuid.UUID) -> int | None:
        async with self._database.transaction() as connection:
            row = (
                await connection.execute(
                    select(dataset_version.c.number)
                    .join(dataset, dataset.c.current_version_id == dataset_version.c.id)
                    .where(dataset.c.id == dataset_id)
                )
            ).first()
            if (
                row is None
                and not (
                    await connection.execute(select(dataset.c.id).where(dataset.c.id == dataset_id))
                ).first()
            ):
                raise NotFoundError("the dataset does not exist")
        return None if row is None else int(row[0])

    async def switch(
        self,
        dataset_id: uuid.UUID,
        version: Any,
        *,
        expected: int | None,
        publish: Callable[[int], Awaitable[str]],
    ) -> int:
        async with self._database.transaction() as connection:
            row = await self._lock(connection, dataset_id)
            current = await self._number(connection, row.current_version_id)
            if current != expected:
                raise ConflictError("the dataset changed while the version was built")
            number = int(
                (
                    await connection.execute(
                        select(func.coalesce(func.max(dataset_version.c.number), 0)).where(
                            dataset_version.c.dataset_id == dataset_id
                        )
                    )
                ).scalar_one()
            )
            number += 1
            path = await publish(number)
            version_id = uuid.uuid7()
            await connection.execute(
                insert(dataset_version).values(
                    id=version_id,
                    dataset_id=dataset_id,
                    number=number,
                    path=path,
                    row_count=version.row_count,
                    bytes=version.size,
                    schema=version.schema,
                    statistics=version.statistics,
                    created_at=self._clock.now(),
                )
            )
            if row.current_version_id is not None:
                # The replaced version starts its retention period, unless a run pinned it.
                await connection.execute(
                    update(dataset_version)
                    .where(
                        dataset_version.c.id == row.current_version_id,
                        dataset_version.c.pinned.is_(False),
                    )
                    .values(expires_at=self._clock.now() + self._retention)
                )
            await connection.execute(
                update(dataset)
                .where(dataset.c.id == dataset_id)
                .values(current_version_id=version_id)
            )
            await audit.record(
                connection,
                self._entry(
                    "data.written",
                    row.workspace_id,
                    dataset_id,
                    dataset_id=dataset_id,
                    row_count=version.row_count,
                    version=number,
                ),
                clock=self._clock,
            )
        return number

    def _entry(
        self, event: str, workspace_id: uuid.UUID, object_id: uuid.UUID, **details: object
    ) -> Entry:
        return Entry(
            event=event,
            actor=self._actor,
            auth=self._auth,
            workspace_id=workspace_id,
            object_type="dataset",
            object_id=object_id,
            details=details,
        )

    async def release(self, dataset_id: uuid.UUID, *, everything: bool) -> list[int]:
        async with self._database.transaction() as connection:
            row = await self._lock(connection, dataset_id)
            due = [
                dataset_version.c.dataset_id == dataset_id,
                dataset_version.c.id != row.current_version_id,
                dataset_version.c.pinned.is_(False),
            ]
            if not everything:
                due.append(dataset_version.c.expires_at <= self._clock.now())
            numbers = (
                await connection.execute(
                    select(dataset_version.c.number).where(*due).order_by(dataset_version.c.number)
                )
            ).scalars()
            removed = [int(number) for number in numbers]
            if not removed:
                return []
            await connection.execute(
                dataset_version.delete().where(*due, dataset_version.c.number.in_(removed))
            )
            await audit.record(
                connection,
                self._entry("object.purged", row.workspace_id, dataset_id),
                clock=self._clock,
            )
        return removed

    async def sweep(
        self,
        dataset_id: uuid.UUID,
        present: Sequence[int],
        remove: Callable[[int], Awaitable[None]],
    ) -> int:
        async with self._database.transaction() as connection:
            await self._lock(connection, dataset_id)
            named = set(
                (
                    await connection.execute(
                        select(dataset_version.c.number).where(
                            dataset_version.c.dataset_id == dataset_id
                        )
                    )
                ).scalars()
            )
            orphans = [number for number in present if number not in named]
            for number in orphans:
                await remove(number)
        return len(orphans)

    async def pin(self, dataset_id: uuid.UUID, number: int) -> None:
        """Keep a version for a run that uses it: retention never removes it while pinned."""
        await self._set_pin(dataset_id, number, pinned=True)

    async def unpin(self, dataset_id: uuid.UUID, number: int) -> None:
        """Release a pin. A version that is not current then lives out a full retention period."""
        await self._set_pin(dataset_id, number, pinned=False)

    async def _set_pin(self, dataset_id: uuid.UUID, number: int, *, pinned: bool) -> None:
        async with self._database.transaction() as connection:
            row = await self._lock(connection, dataset_id)
            version = (
                await connection.execute(
                    select(dataset_version.c.id).where(
                        dataset_version.c.dataset_id == dataset_id,
                        dataset_version.c.number == number,
                    )
                )
            ).first()
            if version is None:
                raise NotFoundError("the version does not exist")
            expires = None
            if not pinned and version.id != row.current_version_id:
                expires = self._clock.now() + self._retention
            await connection.execute(
                update(dataset_version)
                .where(dataset_version.c.id == version.id)
                .values(pinned=pinned, expires_at=expires)
            )
            await audit.record(
                connection,
                self._entry(
                    "dataset.version_pinned" if pinned else "dataset.version_unpinned",
                    row.workspace_id,
                    dataset_id,
                    dataset_id=dataset_id,
                    version=number,
                ),
                clock=self._clock,
            )

    async def versions(self, dataset_id: uuid.UUID) -> list[VersionInfo]:
        """The versions of a dataset, newest first."""
        async with self._database.transaction() as connection:
            await authz.scope_system(connection)
            rows = (
                await connection.execute(
                    select(
                        dataset_version,
                        (dataset.c.current_version_id == dataset_version.c.id).label("is_current"),
                    )
                    .join(dataset, dataset.c.id == dataset_version.c.dataset_id)
                    .where(dataset_version.c.dataset_id == dataset_id)
                    .order_by(dataset_version.c.number.desc())
                )
            ).all()
        return [
            VersionInfo(
                number=row.number,
                created_at=row.created_at,
                row_count=row.row_count,
                bytes=row.bytes,
                current=row.is_current,
                pinned=row.pinned,
                expires_at=row.expires_at,
                schema=row.schema,
                statistics=row.statistics,
            )
            for row in rows
        ]
