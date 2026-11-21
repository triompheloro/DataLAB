# SPDX-License-Identifier: AGPL-3.0-or-later
"""Objects: the common envelope of everything in a workspace (resources.md, "Catalogue:
folders, objects, search"; FR-NAV-004, -005; #63, decisions 5 to 8 and 13).

- `GET /objects` lists what the caller may view, by workspace, folder (`root` for the root),
  type, tag and owner; `GET /objects/{id}` reads one and records the visit (`/me/recent`, and
  `object.opened` once per user, object and day).
- `PATCH /objects/{id}` changes name, description and tags (edit), the folder and the owner
  (manage). The new owner is an active member of the workspace.
- `DELETE /objects/{id}` puts it in the recycle bin (manage).
- `POST /objects/{id}/duplicate` copies it, for a type that registered a `duplicate`.

Each type creates its objects through its own endpoints, with `create_object`.
"""

import uuid
from collections.abc import Sequence
from typing import Annotated, Any

from datalab_common.clock import Clock
from datalab_common.errors import ConflictError
from fastapi import APIRouter, Query, Request, Response
from sqlalchemy import ColumnElement, and_, case, cast, func, insert, literal, or_, select, update
from sqlalchemy.dialects.postgresql import REGCONFIG
from sqlalchemy.dialects.postgresql import insert as upsert
from sqlalchemy.ext.asyncio import AsyncConnection

from datalab_api.audit import service as audit
from datalab_api.audit.schemas import Actor, Entry
from datalab_api.auth import service as auth
from datalab_api.authz import service as authz
from datalab_api.catalogue import access, links, live, paging, registry, schemas
from datalab_api.catalogue.folders import entry
from datalab_api.catalogue.workspaces import IfMatch, Security, UnknownError, _precondition
from datalab_api.catalogue.workspaces import refusals_audited as audited
from datalab_api.db.tables import (
    OBJECT_TYPES,
    group_member,
    object_,
    object_visit,
    user,
    workspace_member,
)

router = APIRouter(prefix="/api/v1/objects", tags=["objects"])
ROOT = "root"
UUID_OR_ROOT = r"^(root|[0-9a-fA-F-]{36})$"


def search_of(name: str, description: str, tags: Sequence[str]) -> ColumnElement[Any]:
    """The search vector of an object (#63, decision 11): the `simple` configuration, so that
    words are matched in any language."""
    words = " ".join([name, description, *tags])
    return func.to_tsvector(cast(literal("simple"), REGCONFIG), literal(words))


def level_column(who: authz.SecurityContext) -> ColumnElement[str]:
    """The caller's level on each row of a listing of objects they may view, in the query itself:
    the same conditions as `authz.visible`, from the highest level down. A token's scopes do not
    lower it, as for `GET /objects/{id}` (`level_of`)."""
    return case(
        (authz.visible(who, "manage", by_scope=False), literal("manage")),
        (authz.visible(who, "edit", by_scope=False), literal("edit")),
        else_=literal("view"),
    ).label("my_permission")


async def levels(
    connection: AsyncConnection, who: authz.SecurityContext, rows: Sequence[Any]
) -> list[schemas.CatalogueObject]:
    """The envelopes of a page of visible objects, with the caller's level on each, in one query
    over the page only."""
    if not rows:
        return []
    found: dict[uuid.UUID, authz.Level] = dict(
        (
            await connection.execute(
                select(object_.c.id, level_column(who)).where(
                    object_.c.id.in_([row.id for row in rows])
                )
            )
        ).all()
    )
    return [envelope(row, found.get(row.id, "view")) for row in rows]


def envelope(row: Any, level: authz.Level | None) -> schemas.CatalogueObject:
    return schemas.CatalogueObject(
        id=row.id,
        type=row.type,
        workspace_id=row.workspace_id,
        folder_id=row.folder_id,
        name=row.name,
        description=row.description,
        tags=list(row.tags),
        owner_id=row.owner_id,
        created_at=row.created_at,
        updated_at=row.updated_at,
        link=links.object_link(row.type, row.workspace_id, row.id),
        etag=paging.etag(row.version),
        my_permission=level,
    )


def object_types(request: Request) -> registry.Registry:
    found: registry.Registry | None = getattr(request.app.state, "object_types", None)
    return found if found is not None else registry.Registry()


async def create_object(
    connection: AsyncConnection,
    who: authz.SecurityContext,
    *,
    workspace_id: uuid.UUID,
    folder_id: uuid.UUID | None,
    object_type: str,
    name: str,
    clock: Clock,
    address: str | None,
    description: str = "",
    tags: Sequence[str] = (),
    object_id: uuid.UUID | None = None,
) -> uuid.UUID:
    """The common row of a new object, owned by the caller, with its `object.created` event; the
    caller must be allowed to put it there. A type then adds its own row with the same id."""
    if object_type not in OBJECT_TYPES:
        raise ValueError(f"unknown object type {object_type!r}")
    await access.require_place(connection, who, workspace_id, folder_id)
    new_id = object_id or uuid.uuid7()
    now = clock.now()
    await connection.execute(
        insert(object_).values(
            id=new_id,
            workspace_id=workspace_id,
            folder_id=folder_id,
            type=object_type,
            name=name,
            description=description,
            tags=list(tags),
            owner_id=who.user_id,
            created_at=now,
            updated_at=now,
            search=search_of(name, description, tags),
        )
    )
    await audit.record(
        connection,
        Entry(
            event="object.created",
            actor=Actor.user(who.user_id),
            auth=who.auth,
            workspace_id=workspace_id,
            object_type=object_type,
            object_id=new_id,
            details={"folder_id": folder_id} if folder_id is not None else {},
            source_addr=address,
        ),
        clock=clock,
    )
    return new_id


def _filters(
    workspace_id: uuid.UUID | None,
    folder_id: str | None,
    types: str | None,
    tag: str | None,
    owner_id: uuid.UUID | None,
) -> list[ColumnElement[bool]]:
    found: list[ColumnElement[bool]] = []
    if workspace_id is not None:
        found.append(object_.c.workspace_id == workspace_id)
    if folder_id == ROOT:
        found.append(object_.c.folder_id.is_(None))
    elif folder_id is not None:
        found.append(object_.c.folder_id == uuid.UUID(folder_id))
    if types:
        found.append(object_.c.type.in_(types.split(",")))
    if tag:
        found.append(literal(tag) == func.any(object_.c.tags))
    if owner_id is not None:
        found.append(object_.c.owner_id == owner_id)
    return found


@router.get("", openapi_extra=authz.requires("signed in", scope="read"))
async def list_objects(
    context: auth.Context,
    who: Security,
    workspace_id: uuid.UUID | None = None,
    folder_id: Annotated[str | None, Query(pattern=UUID_OR_ROOT)] = None,
    type: Annotated[str | None, Query(max_length=200, pattern=r"^[a-z_]+(,[a-z_]+)*$")] = None,
    tag: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
    owner_id: uuid.UUID | None = None,
    limit: paging.Limit = paging.DEFAULT_LIMIT,
    cursor: paging.Cursor = None,
) -> schemas.CatalogueObjects:
    """The objects the caller may view, in creation order (FR-NAV-004)."""
    after = paging.decode_cursor(cursor)
    query = (
        select(object_)
        .where(authz.visible(who, "view"), *_filters(workspace_id, folder_id, type, tag, owner_id))
        .order_by(object_.c.id)
    )
    if after is not None:
        query = query.where(object_.c.id > after)
    async with context.database.transaction() as connection:
        await authz.scope(connection, who)
        rows = (await connection.execute(query.limit(limit + 1))).all()
        page = rows[:limit]
        items = await levels(connection, who, page)
    return schemas.CatalogueObjects(
        items=items,
        next_cursor=paging.encode_cursor(page[-1].id) if len(rows) > limit else None,
    )


async def _visit(
    connection: AsyncConnection,
    who: authz.SecurityContext,
    row: Any,
    clock: Clock,
    address: str | None,
) -> None:
    """The caller's last visit (`/me/recent`), and `object.opened` once per user, object and day
    (audit.md, "Denied attempts")."""
    now = clock.now()
    previous = (
        await connection.execute(
            select(object_visit.c.visited_at).where(
                object_visit.c.user_id == who.user_id, object_visit.c.object_id == row.id
            )
        )
    ).scalar()
    await connection.execute(
        upsert(object_visit)
        .values(user_id=who.user_id, object_id=row.id, visited_at=now)
        .on_conflict_do_update(index_elements=["user_id", "object_id"], set_={"visited_at": now})
    )
    if previous is None or previous.date() != now.date():
        await audit.record(
            connection,
            entry(
                who,
                address,
                "object.opened",
                row.workspace_id,
                row.type,
                row.id,
                day=now.date().isoformat(),
            ),
            clock=clock,
        )


@router.get("/{object_id}", openapi_extra=authz.requires("view", scope="read"))
async def read_object(
    context: auth.Context,
    who: Security,
    caller: auth.AnyCaller,
    object_id: uuid.UUID,
    response: Response,
) -> schemas.CatalogueObject:
    """One object's envelope, if the caller may view it (FR-NAV-005)."""
    async with context.database.transaction() as connection:
        level = await access.level(connection, who, authz.Target.object(object_id))
        row = (await connection.execute(select(object_).where(object_.c.id == object_id))).one()
        await _visit(connection, who, row, context.clock, caller.address)
    response.headers["ETag"] = paging.etag(row.version)
    return envelope(row, level)


async def _locked(connection: AsyncConnection, object_id: uuid.UUID) -> Any:
    row = (
        await connection.execute(select(object_).where(object_.c.id == object_id).with_for_update())
    ).first()
    if row is None:
        raise UnknownError()
    return row


async def is_member(
    connection: AsyncConnection, workspace_id: uuid.UUID, user_id: uuid.UUID
) -> bool:
    """Whether `user_id` is an active member of the workspace, directly or through a group."""
    groups = select(group_member.c.group_id).where(group_member.c.user_id == user_id)
    found = (
        await connection.execute(
            select(workspace_member.c.workspace_id)
            .join(user, user.c.id == user_id)
            .where(
                workspace_member.c.workspace_id == workspace_id,
                user.c.status == "active",
                or_(
                    and_(
                        workspace_member.c.principal_type == "user",
                        workspace_member.c.principal_id == user_id,
                    ),
                    and_(
                        workspace_member.c.principal_type == "group",
                        workspace_member.c.principal_id.in_(groups),
                    ),
                ),
            )
            .limit(1)
        )
    ).first()
    return found is not None


def _refused_event(fields: set[str]) -> str:
    """The event a refused change is recorded as: the most demanding change asked for."""
    if "folder_id" in fields:
        return "object.moved"
    if "owner_id" in fields:
        return "object.owner_changed"
    if "name" in fields:
        return "object.renamed"
    return "object.details_changed"


@router.patch(
    "/{object_id}",
    openapi_extra=authz.requires("edit; manage for move, owner and restricted", scope="write"),
)
async def change_object(
    context: auth.Context,
    who: Security,
    caller: auth.AnyCaller,
    object_id: uuid.UUID,
    change: schemas.ObjectChange,
    response: Response,
    request: Request,
    if_match: IfMatch = None,
) -> schemas.CatalogueObject:
    """Name, description and tags (edit); folder and owner (manage) (FR-NAV-004)."""
    fields = change.model_fields_set
    moving = "folder_id" in fields
    owning = change.owner_id is not None
    async with (
        audited(context, who, _refused_event(fields), None, caller.address),
        context.database.transaction() as connection,
    ):
        needed: authz.Level = "manage" if moving or owning else "edit"
        await access.require(connection, who, needed, authz.Target.object(object_id))
        row = await _locked(connection, object_id)
        _precondition(row, if_match)
        values: dict[str, Any] = {}
        events: list[Entry] = []

        def event(name: str, **details: object) -> None:
            events.append(
                entry(who, caller.address, name, row.workspace_id, row.type, row.id, **details)
            )

        if change.name is not None and change.name != row.name:
            values["name"] = change.name
            event("object.renamed", folder_id=row.folder_id)
        details = [
            name
            for name in ("description", "tags")
            if getattr(change, name) is not None and getattr(change, name) != getattr(row, name)
        ]
        for name in details:
            values[name] = getattr(change, name)
        if details:
            event("object.details_changed", fields=details)
        if moving and change.folder_id != row.folder_id:
            await access.require_place(connection, who, row.workspace_id, change.folder_id)
            values["folder_id"] = change.folder_id
            event("object.moved", folder_id=change.folder_id, previous_folder_id=row.folder_id)
        owner = change.owner_id
        if owner is not None and owner != row.owner_id:
            if not await is_member(connection, row.workspace_id, owner):
                raise ConflictError()
            values["owner_id"] = owner
            event("object.owner_changed", previous_owner_id=row.owner_id, owner_id=owner)
        heard = live.metadata_changes(
            "object", row.id, row.workspace_id, row.folder_id, values, "folder_id"
        )
        if values:
            name = values.get("name", row.name)
            description = values.get("description", row.description)
            tags = values.get("tags", row.tags)
            row = (
                await connection.execute(
                    update(object_)
                    .where(object_.c.id == object_id)
                    .values(
                        **values,
                        search=search_of(name, description, tags),
                        version=object_.c.version + 1,
                        updated_at=context.clock.now(),
                    )
                    .returning(object_)
                )
            ).one()
            for found in events:
                await audit.record(connection, found, clock=context.clock)
        # An owner who gives the object away may keep no access to it.
        level = await authz.level_of(connection, who, authz.Target.object(object_id))
    await live.publish(request, *heard)
    response.headers["ETag"] = paging.etag(row.version)
    return envelope(row, level)


@router.delete(
    "/{object_id}",
    status_code=204,
    response_class=Response,
    openapi_extra=authz.requires("manage", scope="write"),
)
async def delete_object(
    context: auth.Context,
    who: Security,
    caller: auth.AnyCaller,
    object_id: uuid.UUID,
    request: Request,
    if_match: IfMatch = None,
) -> Response:
    """Put an object in the recycle bin (FR-VER-004)."""
    async with (
        audited(context, who, "object.deleted", None, caller.address),
        context.database.transaction() as connection,
    ):
        await access.require(connection, who, "manage", authz.Target.object(object_id))
        row = await _locked(connection, object_id)
        _precondition(row, if_match)
        now = context.clock.now()
        await connection.execute(
            update(object_)
            .where(object_.c.id == object_id)
            .values(deleted_at=now, version=object_.c.version + 1, updated_at=now)
        )
        await audit.record(
            connection,
            entry(
                who,
                caller.address,
                "object.deleted",
                row.workspace_id,
                row.type,
                row.id,
                folder_id=row.folder_id,
            ),
            clock=context.clock,
        )
    await live.publish(
        request, live.changed("deleted", "object", row.id, row.workspace_id, row.folder_id)
    )
    return Response(status_code=204)


@router.post(
    "/{object_id}/duplicate",
    status_code=201,
    openapi_extra=authz.requires("view on source, editor on target", scope="write"),
)
async def duplicate_object(
    context: auth.Context,
    who: Security,
    caller: auth.AnyCaller,
    request: Request,
    object_id: uuid.UUID,
    wanted: schemas.DuplicateRequest,
    response: Response,
) -> schemas.CatalogueObject:
    """A copy, owned by the caller, for a type that can be duplicated (#63, decision 8)."""
    async with (
        audited(context, who, "object.created", None, caller.address),
        context.database.transaction() as connection,
    ):
        # Copying is a write, whatever the source needs.
        await access.require(connection, who, "view", authz.Target.object(object_id), scope="write")
        source = (await connection.execute(select(object_).where(object_.c.id == object_id))).one()
        copy = object_types(request).behaviour(source.type).duplicate
        if copy is None:
            raise ConflictError()
        workspace_id = wanted.workspace_id or source.workspace_id
        folder_id = (
            wanted.folder_id
            if "folder_id" in wanted.model_fields_set
            else (source.folder_id if workspace_id == source.workspace_id else None)
        )
        copy_id = await create_object(
            connection,
            who,
            workspace_id=workspace_id,
            folder_id=folder_id,
            object_type=source.type,
            name=source.name,
            description=source.description,
            tags=source.tags,
            clock=context.clock,
            address=caller.address,
        )
        await copy(connection, source.id, copy_id)
        row = (await connection.execute(select(object_).where(object_.c.id == copy_id))).one()
        level = await access.level(connection, who, authz.Target.object(copy_id))
    response.headers["Location"] = f"/api/v1/objects/{copy_id}"
    response.headers["ETag"] = paging.etag(row.version)
    return envelope(row, level)
