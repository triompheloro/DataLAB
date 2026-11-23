# SPDX-License-Identifier: AGPL-3.0-or-later
"""Groups and their members (resources.md, "Users and groups"; FR-WS-020; #57, decision 14).

Platform administrators see every group and change the local ones; anyone else sees the groups
they belong to. A group of the identity provider is changed there only (403 here). Deleting a
group removes its memberships, in groups and in workspaces. Platform administrators list the
members of any group (#132).
"""

import uuid
from typing import Any

from datalab_common.errors import ConflictError, NotFoundError
from fastapi import APIRouter, Response
from sqlalchemy import delete, insert, select, update
from sqlalchemy.dialects.postgresql import insert as upsert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection

from datalab_api.admin import schemas
from datalab_api.admin.users import (
    PLATFORM,
    Admin,
    AdminCaller,
    Reader,
    _entry,
    _platform_only,
    people,
)
from datalab_api.audit import service as audit
from datalab_api.auth import service as auth
from datalab_api.authz import service as authz
from datalab_api.catalogue import service as catalogue
from datalab_api.db.tables import group, group_member, user, workspace_member

router = APIRouter(prefix="/api/v1/groups", tags=["groups"])
TO_CHANGE = authz.requires("platform admin to change", scope="admin")


def _group(row: Any) -> schemas.Group:
    return schemas.Group(id=row.id, name=row.name, origin=row.origin)


async def _local(connection: AsyncConnection, group_id: uuid.UUID) -> Any:
    """The group, locked; a federated group is refused."""
    row = (
        await connection.execute(select(group).where(group.c.id == group_id).with_for_update())
    ).first()
    if row is None:
        raise NotFoundError()
    if row.origin != "local":
        raise catalogue.RefusedError()
    return row


@router.get("", openapi_extra=authz.requires("platform admin to change", scope="read"))
async def list_groups(
    context: auth.Context,
    who: Reader,
    limit: catalogue.Limit = catalogue.DEFAULT_LIMIT,
    cursor: catalogue.Cursor = None,
) -> schemas.Groups:
    """Every group to a platform administrator; one's own groups to anyone else."""
    after = catalogue.decode_cursor(cursor)
    query = select(group).order_by(group.c.id)
    if not who.is_platform_admin:
        query = query.where(group.c.id.in_(who.group_ids))
    if after is not None:
        query = query.where(group.c.id > after)
    async with context.database.transaction() as connection:
        rows = (await connection.execute(query.limit(limit + 1))).all()
    page = rows[:limit]
    return schemas.Groups(
        items=[_group(row) for row in page],
        next_cursor=catalogue.encode_cursor(page[-1].id) if len(rows) > limit else None,
    )


@router.post("", status_code=201, openapi_extra=TO_CHANGE)
async def create_group(
    context: auth.Context,
    who: Admin,
    caller: AdminCaller,
    wanted: schemas.GroupRequest,
    response: Response,
) -> schemas.Group:
    """A new local group (FR-WS-020)."""
    group_id = uuid.uuid7()
    async with (
        catalogue.refusals_audited(context, who, "group.created", None, caller.address),
        context.database.transaction() as connection,
    ):
        _platform_only(who)
        try:
            async with connection.begin_nested():
                row = (
                    await connection.execute(
                        insert(group)
                        .values(id=group_id, name=wanted.name, origin="local")
                        .returning(group)
                    )
                ).one()
        except IntegrityError:
            raise ConflictError() from None
        await audit.record(
            connection,
            _entry(who, caller, "group.created", group_id=group_id, origin="local"),
            clock=context.clock,
        )
    response.headers["Location"] = f"/api/v1/groups/{group_id}"
    return _group(row)


@router.patch("/{group_id}", openapi_extra=TO_CHANGE)
async def rename_group(
    context: auth.Context,
    who: Admin,
    caller: AdminCaller,
    group_id: uuid.UUID,
    wanted: schemas.GroupRequest,
) -> schemas.Group:
    """Rename a local group."""
    async with (
        catalogue.refusals_audited(context, who, "settings.changed", None, caller.address),
        context.database.transaction() as connection,
    ):
        _platform_only(who)
        row = await _local(connection, group_id)
        if row.name != wanted.name:
            try:
                async with connection.begin_nested():
                    row = (
                        await connection.execute(
                            update(group)
                            .where(group.c.id == group_id)
                            .values(name=wanted.name)
                            .returning(group)
                        )
                    ).one()
            except IntegrityError:
                raise ConflictError() from None
            await audit.record(
                connection,
                _entry(who, caller, "settings.changed", setting="group.name"),
                clock=context.clock,
            )
    return _group(row)


@router.delete("/{group_id}", status_code=204, response_class=Response, openapi_extra=TO_CHANGE)
async def delete_group(
    context: auth.Context, who: Admin, caller: AdminCaller, group_id: uuid.UUID
) -> Response:
    """Delete a local group and its memberships."""
    async with (
        catalogue.refusals_audited(context, who, "group.deleted", None, caller.address),
        context.database.transaction() as connection,
    ):
        _platform_only(who)
        await _local(connection, group_id)
        await connection.execute(
            delete(workspace_member).where(
                workspace_member.c.principal_type == "group",
                workspace_member.c.principal_id == group_id,
            )
        )
        await connection.execute(delete(group).where(group.c.id == group_id))
        await audit.record(
            connection,
            _entry(who, caller, "group.deleted", group_id=group_id, origin="local"),
            clock=context.clock,
        )
    return Response(status_code=204)


@router.get("/{group_id}/members", openapi_extra=PLATFORM)
async def group_members(
    context: auth.Context,
    who: Admin,
    group_id: uuid.UUID,
    limit: catalogue.Limit = catalogue.DEFAULT_LIMIT,
    cursor: catalogue.Cursor = None,
) -> schemas.DirectoryUsers:
    """The members of a local or federated group, by user id (FR-WS-020)."""
    _platform_only(who)
    after = catalogue.decode_cursor(cursor)
    query = (
        select(user)
        .join(group_member, group_member.c.user_id == user.c.id)
        .where(group_member.c.group_id == group_id)
        .order_by(user.c.id)
    )
    if after is not None:
        query = query.where(user.c.id > after)
    async with context.database.transaction() as connection:
        if (
            await connection.execute(select(group.c.id).where(group.c.id == group_id))
        ).first() is None:
            raise NotFoundError()
        rows = (await connection.execute(query.limit(limit + 1))).all()
        page = rows[:limit]
        items = await people(connection, who, page)
    return schemas.DirectoryUsers(
        items=items,
        next_cursor=catalogue.encode_cursor(page[-1].id) if len(rows) > limit else None,
    )


@router.put(
    "/{group_id}/members/{user_id}",
    status_code=204,
    response_class=Response,
    openapi_extra=authz.requires("platform admin", scope="admin"),
)
async def add_to_group(
    context: auth.Context,
    who: Admin,
    caller: AdminCaller,
    group_id: uuid.UUID,
    user_id: uuid.UUID,
) -> Response:
    """Add a user to a local group."""
    async with (
        catalogue.refusals_audited(context, who, "group.member_added", None, caller.address),
        context.database.transaction() as connection,
    ):
        _platform_only(who)
        await _local(connection, group_id)
        if (
            await connection.execute(select(user.c.id).where(user.c.id == user_id))
        ).first() is None:
            raise NotFoundError()
        added = (
            await connection.execute(
                upsert(group_member)
                .values(group_id=group_id, user_id=user_id)
                .on_conflict_do_nothing()
                .returning(group_member.c.user_id)
            )
        ).first()
        if added is not None:
            await audit.record(
                connection,
                _entry(who, caller, "group.member_added", group_id=group_id, user_id=user_id),
                clock=context.clock,
            )
    return Response(status_code=204)


@router.delete(
    "/{group_id}/members/{user_id}",
    status_code=204,
    response_class=Response,
    openapi_extra=PLATFORM,
)
async def remove_from_group(
    context: auth.Context,
    who: Admin,
    caller: AdminCaller,
    group_id: uuid.UUID,
    user_id: uuid.UUID,
) -> Response:
    """Remove a user from a local group."""
    async with (
        catalogue.refusals_audited(context, who, "group.member_removed", None, caller.address),
        context.database.transaction() as connection,
    ):
        _platform_only(who)
        await _local(connection, group_id)
        removed = (
            await connection.execute(
                delete(group_member)
                .where(group_member.c.group_id == group_id, group_member.c.user_id == user_id)
                .returning(group_member.c.user_id)
            )
        ).first()
        if removed is None:
            raise NotFoundError()
        await audit.record(
            connection,
            _entry(who, caller, "group.member_removed", group_id=group_id, user_id=user_id),
            clock=context.clock,
        )
    return Response(status_code=204)
