# SPDX-License-Identifier: AGPL-3.0-or-later
"""The recycle bin (resources.md, recycle-bin rows of "Workspaces"; FR-VER-004; #63,
decision 10).

A deleted object stays in its workspace's bin for `DL_RECYCLE_BIN_DAYS` (30 by default). A
workspace administrator sees, restores and purges everything in it; an editor the objects they
own; anyone else nothing. Restoring puts the object back in its folder, or at the root when that
folder is gone. Purging runs the type's purge, then removes the row with its grants, visits and
favourites. `purge_expired` purges what is past the retention, every hour, until the job queue
(WP-M2-18) takes it over.
"""

import asyncio
import uuid
from datetime import datetime, timedelta
from typing import Any, Final

from datalab_common import logs
from datalab_common.clock import Clock
from datalab_common.database import Database
from fastapi import APIRouter, Request, Response
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from datalab_api.audit import service as audit
from datalab_api.audit.schemas import Actor, Auth, Entry
from datalab_api.auth import service as auth
from datalab_api.authz import service as authz
from datalab_api.catalogue import live, paging, registry, schemas
from datalab_api.catalogue.folders import entry
from datalab_api.catalogue.objects import object_types
from datalab_api.catalogue.workspaces import RefusedError, Security, UnknownError, _roles
from datalab_api.catalogue.workspaces import refusals_audited as audited
from datalab_api.db.tables import object_, permission

workspace_router = APIRouter(prefix="/api/v1/workspaces", tags=["recycle bin"])
object_router = APIRouter(prefix="/api/v1/objects", tags=["recycle bin"])
RULE = "editor (own) or workspace admin"
PURGE_EVERY: Final = timedelta(hours=1)
log = logs.get_logger(__name__)


def _retention(request: Request) -> timedelta:
    found: timedelta = request.app.state.recycle_bin
    return found


def _item(row: Any, retention: timedelta) -> schemas.BinItem:
    return schemas.BinItem(
        id=row.id,
        type=row.type,
        name=row.name,
        folder_id=row.folder_id,
        owner_id=row.owner_id,
        deleted_at=row.deleted_at,
        purge_at=row.deleted_at + retention,
    )


@workspace_router.get(
    "/{workspace_id}/recycle-bin", openapi_extra=authz.requires(RULE, scope="read")
)
async def recycle_bin(
    context: auth.Context,
    who: Security,
    request: Request,
    workspace_id: uuid.UUID,
    limit: paging.Limit = paging.DEFAULT_LIMIT,
    cursor: paging.Cursor = None,
) -> schemas.BinItems:
    """What the caller may restore from a workspace's bin, in deletion order."""
    role = _roles(who).get(workspace_id)
    if role is None:
        raise UnknownError()
    if role == "viewer":
        raise RefusedError()
    after = paging.decode_cursor(cursor)
    query = (
        select(object_)
        .where(object_.c.workspace_id == workspace_id, object_.c.deleted_at.is_not(None))
        .order_by(object_.c.id)
    )
    if role != "administrator":
        query = query.where(object_.c.owner_id == who.user_id)
    if after is not None:
        query = query.where(object_.c.id > after)
    async with context.database.transaction() as connection:
        await authz.scope(connection, who)
        rows = (await connection.execute(query.limit(limit + 1))).all()
    page = rows[:limit]
    retention = _retention(request)
    return schemas.BinItems(
        items=[_item(row, retention) for row in page],
        next_cursor=paging.encode_cursor(page[-1].id) if len(rows) > limit else None,
    )


async def _binned(
    connection: AsyncConnection, who: authz.SecurityContext, object_id: uuid.UUID
) -> Any:
    """The deleted object, locked, if the caller may restore or purge it."""
    await authz.scope(connection, who)
    row = (
        await connection.execute(
            select(object_)
            .where(object_.c.id == object_id, object_.c.deleted_at.is_not(None))
            .with_for_update()
        )
    ).first()
    role = _roles(who).get(row.workspace_id) if row is not None else None
    if row is None or role is None:
        raise UnknownError()
    if role != "administrator" and not (role == "editor" and row.owner_id == who.user_id):
        raise RefusedError()
    return row


@object_router.post("/{object_id}/restore", openapi_extra=authz.requires(RULE, scope="write"))
async def restore(
    context: auth.Context,
    who: Security,
    caller: auth.AnyCaller,
    request: Request,
    object_id: uuid.UUID,
) -> schemas.BinItem:
    """Put a deleted object back where it was, or at the root if its folder is gone."""
    async with (
        audited(context, who, "object.restored", None, caller.address),
        context.database.transaction() as connection,
    ):
        row = await _binned(connection, who, object_id)
        await connection.execute(
            update(object_)
            .where(object_.c.id == object_id)
            .values(deleted_at=None, version=object_.c.version + 1, updated_at=context.clock.now())
        )
        await audit.record(
            connection,
            entry(
                who,
                caller.address,
                "object.restored",
                row.workspace_id,
                row.type,
                row.id,
                folder_id=row.folder_id,
            ),
            clock=context.clock,
        )
    await live.publish(
        request, live.changed("restored", "object", row.id, row.workspace_id, row.folder_id)
    )
    return _item(row, _retention(request))


async def purge(
    connection: AsyncConnection, types: registry.Registry, row: Any, entry_of: Entry, clock: Clock
) -> None:
    """Remove a deleted object for good: the type's rows and files, then the common row."""
    behaviour = types.behaviour(row.type).purge
    if behaviour is not None:
        await behaviour(connection, row.id)
    await connection.execute(
        delete(permission).where(
            permission.c.target_type == "object", permission.c.target_id == row.id
        )
    )
    # Visits and favourites go with it (foreign keys).
    await connection.execute(delete(object_).where(object_.c.id == row.id))
    await audit.record(connection, entry_of, clock=clock)


@object_router.delete(
    "/{object_id}/purge",
    status_code=204,
    response_class=Response,
    openapi_extra=authz.requires(RULE, scope="write"),
)
async def purge_now(
    context: auth.Context,
    who: Security,
    caller: auth.AnyCaller,
    request: Request,
    object_id: uuid.UUID,
) -> Response:
    """Remove a deleted object now, before its retention ends."""
    async with (
        audited(context, who, "object.purged", None, caller.address),
        context.database.transaction() as connection,
    ):
        row = await _binned(connection, who, object_id)
        event = entry(
            who,
            caller.address,
            "object.purged",
            row.workspace_id,
            row.type,
            row.id,
            folder_id=row.folder_id,
        )
        await purge(connection, object_types(request), row, event, context.clock)
    return Response(status_code=204)


async def purge_expired(
    database: Database, types: registry.Registry, clock: Clock, retention: timedelta
) -> int:
    """Purge every object deleted before the retention, one transaction per object. Each round
    takes one due object, skipping one another task holds, so a restore or a second purge running
    at the same time is never undone."""
    cutoff: datetime = clock.now() - retention
    count = 0
    while True:
        async with database.transaction() as connection:
            await authz.scope_system(connection)
            row = (
                await connection.execute(
                    select(object_)
                    .where(object_.c.deleted_at < cutoff)
                    .order_by(object_.c.id)
                    .limit(1)
                    .with_for_update(skip_locked=True)
                )
            ).first()
            if row is None:
                return count
            details = {"folder_id": row.folder_id} if row.folder_id is not None else {}
            await purge(
                connection,
                types,
                row,
                Entry(
                    event="object.purged",
                    actor=Actor.system(),
                    auth=Auth.service(),
                    workspace_id=row.workspace_id,
                    object_type=row.type,
                    object_id=row.id,
                    details=details,
                ),
                clock,
            )
            count += 1


async def purge_periodically(
    database: Database, types: registry.Registry, clock: Clock, retention: timedelta
) -> None:
    """The hourly purge, until the job queue replaces it (WP-M2-18)."""
    while True:
        try:
            await purge_expired(database, types, clock, retention)
        except Exception as error:  # the next round tries again
            log.error("catalogue.purge_failed", "The recycle bin could not be purged", error=error)
        await asyncio.sleep(PURGE_EVERY.total_seconds())
