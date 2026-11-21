# SPDX-License-Identifier: AGPL-3.0-or-later
"""Direct grants on objects and folders (resources.md, `…/permissions`; FR-WS-032; #63,
decision 9).

`GET` reads them and `PUT` replaces the whole list, both with `manage` on the target. Each
principal is a member of the target's workspace: a user directly or through a group, or a group
that is a member (sharing outside the workspace is FR-WS-034, M7). `If-Match` is checked against
the target's version, which every replacement increments. A new or changed level writes
`permission.granted`, a removed one `permission.revoked`.
"""

import uuid
from typing import Any, Literal

from datalab_common.errors import ConflictError, MalformedRequestError
from fastapi import APIRouter, Request, Response
from sqlalchemy import Table, delete, insert, select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from datalab_api.audit import service as audit
from datalab_api.auth import service as auth
from datalab_api.authz import service as authz
from datalab_api.catalogue import access, live, paging, schemas
from datalab_api.catalogue.folders import entry
from datalab_api.catalogue.objects import is_member
from datalab_api.catalogue.workspaces import IfMatch, Security, UnknownError, _precondition
from datalab_api.catalogue.workspaces import refusals_audited as audited
from datalab_api.db.tables import folder, object_, permission, workspace_member

object_router = APIRouter(prefix="/api/v1/objects", tags=["objects"])
folder_router = APIRouter(prefix="/api/v1/folders", tags=["folders"])
MANAGE_READ = authz.requires("manage", scope="read")
MANAGE_WRITE = authz.requires("manage", scope="write")
Kind = Literal["object", "folder"]


def _table(kind: Kind) -> Table:
    return object_ if kind == "object" else folder


async def _target(
    connection: AsyncConnection, kind: Kind, target_id: uuid.UUID, *, lock: bool
) -> Any:
    table = _table(kind)
    query = select(table).where(table.c.id == target_id)
    row = (await connection.execute(query.with_for_update() if lock else query)).first()
    if row is None:
        raise UnknownError()
    return row


async def _grants(connection: AsyncConnection, target_id: uuid.UUID) -> list[schemas.GrantItem]:
    rows = (
        await connection.execute(
            select(permission.c.principal_id, permission.c.principal_type, permission.c.level)
            .where(permission.c.target_id == target_id)
            .order_by(permission.c.principal_id)
        )
    ).all()
    return [
        schemas.GrantItem(
            principal_id=row.principal_id, principal_type=row.principal_type, level=row.level
        )
        for row in rows
    ]


async def _member(
    connection: AsyncConnection, workspace_id: uuid.UUID, item: schemas.GrantItem
) -> bool:
    if item.principal_type == "user":
        return await is_member(connection, workspace_id, item.principal_id)
    found = (
        await connection.execute(
            select(workspace_member.c.principal_id).where(
                workspace_member.c.workspace_id == workspace_id,
                workspace_member.c.principal_type == "group",
                workspace_member.c.principal_id == item.principal_id,
            )
        )
    ).first()
    return found is not None


async def read(
    context: auth.Authentication,
    who: authz.SecurityContext,
    kind: Kind,
    target_id: uuid.UUID,
    response: Response,
) -> schemas.Grants:
    async with context.database.transaction() as connection:
        await access.require(connection, who, "manage", authz.Target(kind, target_id), scope="read")
        row = await _target(connection, kind, target_id, lock=False)
        items = await _grants(connection, target_id)
    response.headers["ETag"] = paging.etag(row.version)
    return schemas.Grants(items=items, etag=paging.etag(row.version))


async def replace(
    context: auth.Authentication,
    who: authz.SecurityContext,
    address: str | None,
    kind: Kind,
    target_id: uuid.UUID,
    wanted: schemas.GrantsRequest,
    if_match: str | None,
    response: Response,
    request: Request,
) -> schemas.Grants:
    principals = [item.principal_id for item in wanted.items]
    if len(set(principals)) != len(principals):
        raise MalformedRequestError()
    async with (
        audited(context, who, "permission.granted", None, address),
        context.database.transaction() as connection,
    ):
        await access.require(connection, who, "manage", authz.Target(kind, target_id))
        row = await _target(connection, kind, target_id, lock=True)
        _precondition(row, if_match)
        for item in wanted.items:
            if not await _member(connection, row.workspace_id, item):
                raise ConflictError()
        current = {item.principal_id: item for item in await _grants(connection, target_id)}
        wanted_by_id = {item.principal_id: item for item in wanted.items}
        object_type = row.type if kind == "object" else "folder"
        touched: list[tuple[uuid.UUID, str]] = []

        async def record(event: str, item: schemas.GrantItem) -> None:
            touched.append((item.principal_id, item.principal_type))
            await audit.record(
                connection,
                entry(
                    who,
                    address,
                    event,
                    row.workspace_id,
                    object_type,
                    target_id,
                    target_id=target_id,
                    target_type=kind,
                    principal_id=item.principal_id,
                    principal_type=item.principal_type,
                    level=item.level,
                ),
                clock=context.clock,
            )

        for principal_id, item in current.items():
            if principal_id not in wanted_by_id:
                await connection.execute(
                    delete(permission).where(
                        permission.c.target_id == target_id,
                        permission.c.principal_id == principal_id,
                    )
                )
                await record("permission.revoked", item)
        for principal_id, item in wanted_by_id.items():
            before = current.get(principal_id)
            if (
                before is not None
                and before.level == item.level
                and before.principal_type == item.principal_type
            ):
                continue
            if before is not None:
                await connection.execute(
                    delete(permission).where(
                        permission.c.target_id == target_id,
                        permission.c.principal_id == principal_id,
                    )
                )
            await connection.execute(
                insert(permission).values(
                    id=uuid.uuid7(),
                    workspace_id=row.workspace_id,
                    target_id=target_id,
                    target_type=kind,
                    principal_id=principal_id,
                    principal_type=item.principal_type,
                    level=item.level,
                )
            )
            await record("permission.granted", item)
        table = _table(kind)
        version = (
            await connection.execute(
                update(table)
                .where(table.c.id == target_id)
                .values(version=table.c.version + 1)
                .returning(table.c.version)
            )
        ).scalar_one()
        items = await _grants(connection, target_id)
        affected = await live.users_of(connection, touched)
    await live.publish(request, live.permission_changed(target_id, affected))
    response.headers["ETag"] = paging.etag(version)
    return schemas.Grants(items=items, etag=paging.etag(version))


@object_router.get("/{object_id}/permissions", openapi_extra=MANAGE_READ)
async def object_grants(
    context: auth.Context, who: Security, object_id: uuid.UUID, response: Response
) -> schemas.Grants:
    """The direct grants of an object (FR-WS-032)."""
    return await read(context, who, "object", object_id, response)


@object_router.put("/{object_id}/permissions", openapi_extra=MANAGE_WRITE)
async def replace_object_grants(
    context: auth.Context,
    who: Security,
    caller: auth.AnyCaller,
    object_id: uuid.UUID,
    wanted: schemas.GrantsRequest,
    response: Response,
    request: Request,
    if_match: IfMatch = None,
) -> schemas.Grants:
    """Replace the direct grants of an object (FR-WS-032)."""
    return await replace(
        context, who, caller.address, "object", object_id, wanted, if_match, response, request
    )


@folder_router.get("/{folder_id}/permissions", openapi_extra=MANAGE_READ)
async def folder_grants(
    context: auth.Context, who: Security, folder_id: uuid.UUID, response: Response
) -> schemas.Grants:
    """The direct grants of a folder, inherited by its content (FR-WS-032)."""
    return await read(context, who, "folder", folder_id, response)


@folder_router.put("/{folder_id}/permissions", openapi_extra=MANAGE_WRITE)
async def replace_folder_grants(
    context: auth.Context,
    who: Security,
    caller: auth.AnyCaller,
    folder_id: uuid.UUID,
    wanted: schemas.GrantsRequest,
    response: Response,
    request: Request,
    if_match: IfMatch = None,
) -> schemas.Grants:
    """Replace the direct grants of a folder (FR-WS-032)."""
    return await replace(
        context, who, caller.address, "folder", folder_id, wanted, if_match, response, request
    )
