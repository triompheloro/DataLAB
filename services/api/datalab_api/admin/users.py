# SPDX-License-Identifier: AGPL-3.0-or-later
"""People: the directory, attributes, deactivation and reassignment
(resources.md, "Users and groups"; FR-WS-020, -021; #57, decision 14).

- `GET /users`, `GET /users/{id}`: a platform administrator sees everyone; anyone else sees
  themselves and the people who share a workspace with them. Anyone else is not found.
- `PATCH /users/{id}`: attributes set by administrators. The platform flag follows the realm
  role `platform-admin` at sign-in and is changed at the identity server (#57, decision 17).
- `POST /users/{id}/deactivate`: sessions and tokens end in the same transaction; what the
  user owns stays theirs. `POST /users/{id}/reactivate` lets them sign in again.
- `POST /users/{id}/reassign`: the user's objects get another owner.

A platform administrator also reads each user's origin, groups and last sign-in (#132).

The last active platform administrator stays active (409).
"""

import uuid
from collections.abc import Sequence
from typing import Annotated, Any

from datalab_common import events
from datalab_common.errors import ConflictError, NotFoundError
from fastapi import APIRouter, Depends, Request
from sqlalchemy import Select, delete, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncConnection

from datalab_api.admin import schemas
from datalab_api.audit import service as audit
from datalab_api.audit.schemas import Actor, Entry
from datalab_api.auth import service as auth
from datalab_api.authz import service as authz
from datalab_api.catalogue import service as catalogue
from datalab_api.db.tables import (
    api_token,
    group,
    group_member,
    object_,
    session,
    user,
    user_attribute,
    workspace,
    workspace_member,
)

router = APIRouter(prefix="/api/v1/users", tags=["users"])
Reader = Annotated[authz.SecurityContext, Depends(catalogue.security)]
PLATFORM = authz.requires("platform admin", scope="admin")


# One dependency, so that a request resolves its caller once (and counts once against limits).
AdminCaller = Annotated[auth.Caller, Depends(auth.caller("admin"))]


async def _admin_security(context: auth.Context, caller: AdminCaller) -> authz.SecurityContext:
    return await catalogue.security(context, caller)


Admin = Annotated[authz.SecurityContext, Depends(_admin_security)]


def _platform_only(who: authz.SecurityContext) -> None:
    if not who.is_platform_admin:
        raise catalogue.RefusedError()


def _member_of(user_id: uuid.UUID) -> Any:
    """The workspaces where `user_id` is a member, directly or through a group."""
    groups_of = select(group_member.c.group_id).where(group_member.c.user_id == user_id)
    return select(workspace_member.c.workspace_id).where(
        or_(
            workspace_member.c.principal_id == user_id,
            workspace_member.c.principal_id.in_(groups_of),
        )
    )


def _shared_with(user_id: uuid.UUID, bound_to: uuid.UUID | None) -> Any:
    """The users who share a workspace with `user_id`, directly or through a group; with a
    token bound to a workspace, that workspace only (#57, decision 16)."""
    groups_of = select(group_member.c.group_id).where(group_member.c.user_id == user_id)
    mine = (
        select(workspace_member.c.workspace_id)
        .join(workspace, workspace.c.id == workspace_member.c.workspace_id)
        .where(
            ~workspace.c.is_personal,
            or_(
                workspace_member.c.principal_id == user_id,
                workspace_member.c.principal_id.in_(groups_of),
            ),
        )
    )
    if bound_to is not None:
        mine = mine.where(workspace_member.c.workspace_id == bound_to)
    members = select(workspace_member.c.principal_id, workspace_member.c.principal_type).where(
        workspace_member.c.workspace_id.in_(mine)
    )
    direct = members.where(workspace_member.c.principal_type == "user").with_only_columns(
        workspace_member.c.principal_id
    )
    through = select(group_member.c.user_id).where(
        group_member.c.group_id.in_(
            members.where(workspace_member.c.principal_type == "group").with_only_columns(
                workspace_member.c.principal_id
            )
        )
    )
    return or_(user.c.id == user_id, user.c.id.in_(direct), user.c.id.in_(through))


def _visible(who: authz.SecurityContext, query: Select[Any]) -> Select[Any]:
    return (
        query
        if who.is_platform_admin
        else query.where(_shared_with(who.user_id, who.token_workspace_id))
    )


def _person(row: Any, groups: list[schemas.Group] | None) -> schemas.DirectoryUser:
    """A person; with their groups, the details only a platform administrator reads."""
    return schemas.DirectoryUser(
        id=row.id,
        email=row.email,
        display_name=row.display_name,
        status=row.status,
        is_platform_admin=row.is_platform_admin,
        administration=None
        if groups is None
        else schemas.UserAdministration(
            origin=row.origin, groups=groups, last_sign_in_at=row.last_sign_in
        ),
    )


async def people(
    connection: AsyncConnection, who: authz.SecurityContext, rows: Sequence[Any]
) -> list[schemas.DirectoryUser]:
    """The persons of `rows` as `who` may read them."""
    if not who.is_platform_admin:
        return [_person(row, None) for row in rows]
    found: dict[uuid.UUID, list[schemas.Group]] = {row.id: [] for row in rows}
    memberships = await connection.execute(
        select(group_member.c.user_id, group.c.id, group.c.name, group.c.origin)
        .join(group, group.c.id == group_member.c.group_id)
        .where(group_member.c.user_id.in_(list(found)))
        .order_by(group.c.name, group.c.id)
    )
    for item in memberships:
        found[item.user_id].append(schemas.Group(id=item.id, name=item.name, origin=item.origin))
    return [_person(row, found[row.id]) for row in rows]


@router.get("", openapi_extra=authz.requires("signed in", scope="read"))
async def directory(
    context: auth.Context,
    who: Reader,
    limit: catalogue.Limit = catalogue.DEFAULT_LIMIT,
    cursor: catalogue.Cursor = None,
) -> schemas.DirectoryUsers:
    """The people the caller may know of (FR-WS-020)."""
    after = catalogue.decode_cursor(cursor)
    query = _visible(who, select(user).order_by(user.c.id))
    if after is not None:
        query = query.where(user.c.id > after)
    async with context.database.transaction() as connection:
        rows = (await connection.execute(query.limit(limit + 1))).all()
        page = rows[:limit]
        items = await people(connection, who, page)
    return schemas.DirectoryUsers(
        items=items,
        next_cursor=catalogue.encode_cursor(page[-1].id) if len(rows) > limit else None,
    )


@router.get("/{user_id}", openapi_extra=authz.requires("signed in", scope="read"))
async def person(context: auth.Context, who: Reader, user_id: uuid.UUID) -> schemas.DirectoryUser:
    """One person the caller may know of."""
    async with context.database.transaction() as connection:
        row = (
            await connection.execute(_visible(who, select(user).where(user.c.id == user_id)))
        ).first()
        if row is None:
            raise NotFoundError()
        [found] = await people(connection, who, [row])
    return found


async def _locked(connection: AsyncConnection, user_id: uuid.UUID) -> Any:
    row = (
        await connection.execute(select(user).where(user.c.id == user_id).with_for_update())
    ).first()
    if row is None:
        raise NotFoundError()
    return row


async def _another_platform_admin(connection: AsyncConnection, user_id: uuid.UUID) -> bool:
    # Every active platform administrator is locked, so two changes cannot each count the other.
    others = (
        await connection.execute(
            select(user.c.id)
            .where(user.c.is_platform_admin, user.c.status == "active")
            .order_by(user.c.id)
            .with_for_update()
        )
    ).scalars()
    return any(found != user_id for found in others)


def _entry(who: authz.SecurityContext, caller: auth.Caller, event: str, **details: object) -> Entry:
    return Entry(
        event=event,
        actor=Actor.user(who.user_id),
        auth=who.auth,
        details=details,
        source_addr=caller.address,
    )


@router.patch("/{user_id}", openapi_extra=PLATFORM)
async def change_user(
    context: auth.Context,
    who: Admin,
    caller: AdminCaller,
    user_id: uuid.UUID,
    change: schemas.UserChange,
) -> schemas.DirectoryUser:
    """Attributes (FR-WS-020)."""
    async with (
        catalogue.refusals_audited(context, who, "user.attribute_changed", None, caller.address),
        context.database.transaction() as connection,
    ):
        _platform_only(who)
        row = await _locked(connection, user_id)
        events: list[Entry] = []
        for name, value in sorted((change.attributes or {}).items()):
            source = (
                await connection.execute(
                    select(user_attribute.c.source).where(
                        user_attribute.c.user_id == user_id, user_attribute.c.name == name
                    )
                )
            ).scalar()
            if source == "identity_provider":
                raise ConflictError()
            if value is None:
                if source is None:
                    continue
                await connection.execute(
                    delete(user_attribute).where(
                        user_attribute.c.user_id == user_id, user_attribute.c.name == name
                    )
                )
            else:
                await connection.execute(
                    insert(user_attribute)
                    .values(user_id=user_id, name=name, value=value, source="administrator")
                    .on_conflict_do_update(
                        index_elements=["user_id", "name"],
                        set_={"value": value},
                        # A value the identity provider set meanwhile stays its own.
                        where=user_attribute.c.source == "administrator",
                    )
                )
            events.append(
                _entry(
                    who,
                    caller,
                    "user.attribute_changed",
                    user_id=user_id,
                    attribute=name,
                    source="administrator",
                )
            )
        for entry in events:
            await audit.record(connection, entry, clock=context.clock)
        row = await _locked(connection, user_id)
        [found] = await people(connection, who, [row])
    return found


@router.post("/{user_id}/deactivate", openapi_extra=PLATFORM)
async def deactivate(
    context: auth.Context, who: Admin, caller: AdminCaller, user_id: uuid.UUID, request: Request
) -> schemas.DirectoryUser:
    """Deactivate a user: their sessions and tokens end now; what they own stays (FR-WS-021)."""
    now = context.clock.now()
    ended = False
    async with (
        catalogue.refusals_audited(context, who, "user.deactivated", None, caller.address),
        context.database.transaction() as connection,
    ):
        _platform_only(who)
        row = await _locked(connection, user_id)
        if row.status == "active":
            if row.is_platform_admin and not await _another_platform_admin(connection, user_id):
                raise ConflictError()
            await connection.execute(
                update(user).where(user.c.id == user_id).values(status="deactivated")
            )
            await connection.execute(
                update(session)
                .where(session.c.user_id == user_id, session.c.revoked_at.is_(None))
                .values(revoked_at=now, id_token=None)
            )
            await connection.execute(
                update(api_token)
                .where(api_token.c.user_id == user_id, api_token.c.revoked_at.is_(None))
                .values(revoked_at=now)
            )
            await audit.record(
                connection,
                _entry(who, caller, "user.deactivated", user_id=user_id),
                clock=context.clock,
            )
            ended = True
        row = await _locked(connection, user_id)
        [found] = await people(connection, who, [row])
    if ended:
        # Every open tab of the user hears it at once (realtime.md, "Session"; #86).
        await events.channel(request.app).publish(
            events.Event(
                "session.ended", {"reason": "deactivated"}, (events.Audience.of_users(user_id),)
            )
        )
    return found


@router.post("/{user_id}/reactivate", openapi_extra=PLATFORM)
async def reactivate(
    context: auth.Context, who: Admin, caller: AdminCaller, user_id: uuid.UUID
) -> schemas.DirectoryUser:
    """Let a deactivated user sign in again; ended sessions and tokens stay ended (FR-WS-021)."""
    async with (
        catalogue.refusals_audited(context, who, "user.reactivated", None, caller.address),
        context.database.transaction() as connection,
    ):
        _platform_only(who)
        row = await _locked(connection, user_id)
        if row.status == "deactivated":
            await connection.execute(
                update(user).where(user.c.id == user_id).values(status="active")
            )
            await audit.record(
                connection,
                _entry(who, caller, "user.reactivated", user_id=user_id),
                clock=context.clock,
            )
        row = await _locked(connection, user_id)
        [found] = await people(connection, who, [row])
    return found


@router.post("/{user_id}/reassign", openapi_extra=PLATFORM)
async def reassign(
    context: auth.Context,
    who: Admin,
    caller: AdminCaller,
    user_id: uuid.UUID,
    wanted: schemas.Reassignment,
) -> schemas.Reassigned:
    """Give every object of a user to another active user (FR-WS-021)."""
    async with (
        catalogue.refusals_audited(context, who, "object.owner_changed", None, caller.address),
        context.database.transaction() as connection,
    ):
        _platform_only(who)
        await _locked(connection, user_id)
        target = await _locked(connection, wanted.owner_id)
        if target.status != "active" or wanted.owner_id == user_id:
            raise ConflictError()
        # The workspaces of that user's objects only (row-level security).
        await authz.scope_owner(connection, user_id)
        # The new owner must already belong to each of them: a reassignment opens no workspace
        # to anyone (NFR-SEC-041; #57, decision 16).
        outside = (
            await connection.execute(
                select(object_.c.id)
                .where(
                    object_.c.owner_id == user_id,
                    object_.c.workspace_id.not_in(_member_of(wanted.owner_id)),
                )
                .limit(1)
            )
        ).first()
        if outside is not None:
            raise ConflictError()
        moved = (
            await connection.execute(
                update(object_)
                .where(object_.c.owner_id == user_id)
                .values(owner_id=wanted.owner_id)
                .returning(object_.c.id, object_.c.workspace_id, object_.c.type)
            )
        ).all()
        for item in moved:
            await audit.record(
                connection,
                Entry(
                    event="object.owner_changed",
                    actor=Actor.user(who.user_id),
                    auth=who.auth,
                    workspace_id=item.workspace_id,
                    object_type=item.type,
                    object_id=item.id,
                    details={"previous_owner_id": user_id, "owner_id": wanted.owner_id},
                    source_addr=caller.address,
                ),
                clock=context.clock,
            )
    return schemas.Reassigned(count=len(moved))
