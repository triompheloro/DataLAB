# SPDX-License-Identifier: AGPL-3.0-or-later
"""Members of a workspace and their roles (resources.md, "Workspaces"; FR-WS-023; #57).

- `GET …/members`: every member, to any member of the workspace, in order of principal id.
- `PUT …/members/{principal_id}`: add a user or a group, or change its role, by an
  administrator (`workspace.member_added`, `workspace.role_changed`).
- `DELETE …/members/{principal_id}`: remove it (`workspace.member_removed`).

A workspace keeps at least one active user who administers it, directly or through a group: a
change that would leave none is a conflict (409, decision 11). A personal workspace takes no
member (403, decision 10).
"""

import uuid
from typing import Any

from datalab_common.errors import ConflictError, NotFoundError
from fastapi import APIRouter, Request, Response
from sqlalchemy import delete, func, insert, literal, or_, select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from datalab_api.audit import service as audit
from datalab_api.audit.schemas import Actor, Entry
from datalab_api.auth import service as auth
from datalab_api.authz import service as authz
from datalab_api.catalogue import live, paging, schemas
from datalab_api.catalogue.workspaces import (
    RefusedError,
    Security,
    _roles,
    administered,
    refusals_audited,
)
from datalab_api.db.tables import group, group_member, user, workspace_member

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}/members", tags=["workspaces"])


def _names() -> Any:
    """Each principal with its display name: users and groups."""
    users = select(user.c.id, user.c.display_name.label("name"), literal("user").label("kind"))
    groups = select(group.c.id, group.c.name, literal("group"))
    return users.union_all(groups).subquery("principal")


async def _active_administrators(connection: AsyncConnection, workspace_id: uuid.UUID) -> int:
    admins = select(workspace_member.c.principal_id, workspace_member.c.principal_type).where(
        workspace_member.c.workspace_id == workspace_id,
        workspace_member.c.role == "administrator",
    )
    direct = admins.where(workspace_member.c.principal_type == "user").with_only_columns(
        workspace_member.c.principal_id
    )
    through_groups = select(group_member.c.user_id).where(
        group_member.c.group_id.in_(
            admins.where(workspace_member.c.principal_type == "group").with_only_columns(
                workspace_member.c.principal_id
            )
        )
    )
    return (
        await connection.execute(
            select(func.count()).where(
                user.c.status == "active",
                or_(user.c.id.in_(direct), user.c.id.in_(through_groups)),
            )
        )
    ).scalar_one()


def _member(row: Any) -> schemas.Member:
    return schemas.Member(
        principal_id=row.principal_id,
        principal_type=row.principal_type,
        name=row.name,
        role=row.role,
    )


@router.get(
    "",
    response_model_exclude_none=True,
    openapi_extra=authz.requires("workspace admin to change", scope="read"),
)
async def list_members(
    context: auth.Context,
    who: Security,
    workspace_id: uuid.UUID,
    limit: paging.Limit = paging.DEFAULT_LIMIT,
    cursor: paging.Cursor = None,
) -> schemas.Members:
    """The members of a workspace and their roles (FR-WS-023)."""
    if workspace_id not in _roles(who):
        raise NotFoundError()
    after = paging.decode_cursor(cursor)
    names = _names()
    query = (
        select(workspace_member, names.c.name)
        .join(names, names.c.id == workspace_member.c.principal_id)
        .where(workspace_member.c.workspace_id == workspace_id)
        .order_by(workspace_member.c.principal_id)
    )
    if after is not None:
        query = query.where(workspace_member.c.principal_id > after)
    async with context.database.transaction() as connection:
        rows = (await connection.execute(query.limit(limit + 1))).all()
    page = rows[:limit]
    return schemas.Members(
        items=[_member(row) for row in page],
        next_cursor=paging.encode_cursor(page[-1].principal_id) if len(rows) > limit else None,
    )


@router.put(
    "/{principal_id}",
    response_model_exclude_none=True,
    openapi_extra=authz.requires("workspace admin to change", scope="write"),
)
async def put_member(
    context: auth.Context,
    who: Security,
    caller: auth.AnyCaller,
    workspace_id: uuid.UUID,
    principal_id: uuid.UUID,
    wanted: schemas.MemberRequest,
    request: Request,
) -> schemas.Member:
    """Add a member, or change the role of one (FR-WS-023)."""
    names = _names()
    async with (
        refusals_audited(context, who, "workspace.member_added", workspace_id, caller.address),
        context.database.transaction() as connection,
    ):
        found = await administered(connection, who, workspace_id)
        if found.is_personal:
            raise RefusedError()
        name = (
            await connection.execute(
                select(names.c.name).where(
                    names.c.id == principal_id, names.c.kind == wanted.principal_type
                )
            )
        ).scalar()
        if name is None:
            raise NotFoundError()
        previous = (
            await connection.execute(
                select(workspace_member.c.role)
                .where(
                    workspace_member.c.workspace_id == workspace_id,
                    workspace_member.c.principal_id == principal_id,
                )
                .with_for_update()
            )
        ).scalar()
        values = {"principal_type": wanted.principal_type, "role": wanted.role}
        if previous is None:
            await connection.execute(
                insert(workspace_member).values(
                    workspace_id=workspace_id, principal_id=principal_id, **values
                )
            )
            event, details = "workspace.member_added", {"role": wanted.role}
        elif previous != wanted.role:
            await connection.execute(
                update(workspace_member)
                .where(
                    workspace_member.c.workspace_id == workspace_id,
                    workspace_member.c.principal_id == principal_id,
                )
                .values(role=wanted.role)
            )
            event = "workspace.role_changed"
            details = {"role": wanted.role, "previous_role": previous}
            if await _active_administrators(connection, workspace_id) == 0:
                raise ConflictError()
        else:
            return schemas.Member(
                principal_id=principal_id,
                name=name,
                **values,  # type: ignore[arg-type]
            )
        await audit.record(
            connection,
            Entry(
                event=event,
                actor=Actor.user(who.user_id),
                auth=who.auth,
                workspace_id=workspace_id,
                details={
                    "principal_id": principal_id,
                    "principal_type": wanted.principal_type,
                    **details,
                },
                source_addr=caller.address,
            ),
            clock=context.clock,
        )
        affected = await live.users_of(connection, [(principal_id, wanted.principal_type)])
    await live.publish(request, live.permission_changed(workspace_id, affected))
    return schemas.Member(principal_id=principal_id, name=name, **values)  # type: ignore[arg-type]


@router.delete(
    "/{principal_id}",
    status_code=204,
    response_class=Response,
    openapi_extra=authz.requires("workspace admin to change", scope="write"),
)
async def remove_member(
    context: auth.Context,
    who: Security,
    caller: auth.AnyCaller,
    workspace_id: uuid.UUID,
    principal_id: uuid.UUID,
    request: Request,
) -> Response:
    """Remove a member from a workspace (FR-WS-023)."""
    async with (
        refusals_audited(context, who, "workspace.member_removed", workspace_id, caller.address),
        context.database.transaction() as connection,
    ):
        await administered(connection, who, workspace_id)
        removed = (
            await connection.execute(
                delete(workspace_member)
                .where(
                    workspace_member.c.workspace_id == workspace_id,
                    workspace_member.c.principal_id == principal_id,
                )
                .returning(workspace_member.c.principal_type, workspace_member.c.role)
            )
        ).first()
        if removed is None:
            raise NotFoundError()
        if await _active_administrators(connection, workspace_id) == 0:
            raise ConflictError()
        await audit.record(
            connection,
            Entry(
                event="workspace.member_removed",
                actor=Actor.user(who.user_id),
                auth=who.auth,
                workspace_id=workspace_id,
                details={
                    "principal_id": principal_id,
                    "principal_type": removed.principal_type,
                    "previous_role": removed.role,
                },
                source_addr=caller.address,
            ),
            clock=context.clock,
        )
        affected = await live.users_of(connection, [(principal_id, removed.principal_type)])
    await live.publish(request, live.permission_changed(workspace_id, affected))
    return Response(status_code=204)
