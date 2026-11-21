# SPDX-License-Identifier: AGPL-3.0-or-later
"""Folders (resources.md, "Catalogue: folders, objects, search"; FR-NAV-002; #63, decisions 2 to 4).

- `GET /folders?workspace_id=&parent_id=` lists the sub-folders the caller may view (the root
  when `parent_id` is absent); `GET /folders/{id}` reads one (view).
- `POST /folders` creates one: edit on the parent, or the editor role at the root.
- `PATCH /folders/{id}` renames or moves it (manage; edit on the new parent). A folder never goes
  into itself or a descendant, nor deeper than ten levels.
- `DELETE /folders/{id}` deletes an empty folder for good, with its grants (manage); objects of it
  in the recycle bin go back to the root when restored.
"""

import uuid
from typing import Any

from datalab_common.errors import ConflictError
from fastapi import APIRouter, Request, Response
from sqlalchemy import delete, insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import Executable

from datalab_api.audit import service as audit
from datalab_api.audit.schemas import Actor, Entry
from datalab_api.auth import service as auth
from datalab_api.authz import service as authz
from datalab_api.catalogue import access, links, live, paging, schemas
from datalab_api.catalogue.workspaces import IfMatch, Security, UnknownError, _precondition
from datalab_api.catalogue.workspaces import refusals_audited as audited
from datalab_api.db.tables import folder, object_, permission

router = APIRouter(prefix="/api/v1/folders", tags=["folders"])
VIEW = authz.requires("view", scope="read")
MANAGE = authz.requires("manage", scope="write")


def _folder(row: Any, level: authz.Level) -> schemas.Folder:
    return schemas.Folder(
        id=row.id,
        workspace_id=row.workspace_id,
        parent_id=row.parent_id,
        name=row.name,
        link=links.folder_link(row.workspace_id, row.id),
        etag=paging.etag(row.version),
        my_permission=level,
    )


def entry(
    who: authz.SecurityContext,
    address: str | None,
    event: str,
    workspace_id: uuid.UUID,
    object_type: str,
    object_id: uuid.UUID,
    **details: object,
) -> Entry:
    return Entry(
        event=event,
        actor=Actor.user(who.user_id),
        auth=who.auth,
        workspace_id=workspace_id,
        object_type=object_type,
        object_id=object_id,
        # A folder at the root has no folder: the field is left out (audit details are never null).
        details={name: value for name, value in details.items() if value is not None},
        source_addr=address,
    )


async def _locked(connection: AsyncConnection, folder_id: uuid.UUID) -> Any:
    row = (
        await connection.execute(select(folder).where(folder.c.id == folder_id).with_for_update())
    ).first()
    if row is None:
        raise UnknownError()
    return row


async def _named(connection: AsyncConnection, statement: Executable) -> Any:
    """Run an insert or update of a folder's name or place; a sibling of that name is 409."""
    try:
        async with connection.begin_nested():
            return (await connection.execute(statement)).one()
    except IntegrityError:
        raise ConflictError() from None


@router.get("", openapi_extra=authz.requires("signed in", scope="read"))
async def list_folders(
    context: auth.Context,
    who: Security,
    workspace_id: uuid.UUID,
    parent_id: uuid.UUID | None = None,
    limit: paging.Limit = paging.DEFAULT_LIMIT,
    cursor: paging.Cursor = None,
) -> schemas.Folders:
    """The sub-folders of `parent_id` (the root when absent) the caller may view."""
    after = paging.decode_cursor(cursor)
    query = (
        select(folder)
        .where(
            folder.c.workspace_id == workspace_id,
            folder.c.parent_id == parent_id if parent_id else folder.c.parent_id.is_(None),
            authz.visible_folders(who, "view"),
        )
        .order_by(folder.c.id)
    )
    if after is not None:
        query = query.where(folder.c.id > after)
    async with context.database.transaction() as connection:
        await authz.scope(connection, who)
        rows = (await connection.execute(query.limit(limit + 1))).all()
        page = rows[:limit]
        items = [
            _folder(row, await access.level(connection, who, authz.Target.folder(row.id)))
            for row in page
        ]
    return schemas.Folders(
        items=items,
        next_cursor=paging.encode_cursor(page[-1].id) if len(rows) > limit else None,
    )


@router.get("/{folder_id}", openapi_extra=VIEW)
async def read_folder(
    context: auth.Context, who: Security, folder_id: uuid.UUID, response: Response
) -> schemas.Folder:
    async with context.database.transaction() as connection:
        level = await access.level(connection, who, authz.Target.folder(folder_id))
        row = (await connection.execute(select(folder).where(folder.c.id == folder_id))).one()
    response.headers["ETag"] = paging.etag(row.version)
    return _folder(row, level)


@router.post("", status_code=201, openapi_extra=authz.requires("editor", scope="write"))
async def create_folder(
    context: auth.Context,
    who: Security,
    caller: auth.AnyCaller,
    wanted: schemas.FolderRequest,
    response: Response,
) -> schemas.Folder:
    """A folder at the root or in a folder the caller may edit (FR-NAV-002)."""
    folder_id = uuid.uuid7()
    async with (
        audited(context, who, "object.created", wanted.workspace_id, caller.address),
        context.database.transaction() as connection,
    ):
        await access.require_place(connection, who, wanted.workspace_id, wanted.parent_id)
        await access.lock_tree(connection, wanted.workspace_id)
        if await access.depth(connection, wanted.parent_id) >= access.MAX_DEPTH:
            raise ConflictError()
        row = await _named(
            connection,
            insert(folder)
            .values(
                id=folder_id,
                workspace_id=wanted.workspace_id,
                parent_id=wanted.parent_id,
                name=wanted.name,
            )
            .returning(folder),
        )
        await audit.record(
            connection,
            entry(
                who,
                caller.address,
                "object.created",
                wanted.workspace_id,
                "folder",
                folder_id,
                folder_id=wanted.parent_id,
            ),
            clock=context.clock,
        )
        level = await access.level(connection, who, authz.Target.folder(folder_id))
    response.headers["Location"] = f"/api/v1/folders/{folder_id}"
    response.headers["ETag"] = paging.etag(row.version)
    return _folder(row, level)


@router.patch("/{folder_id}", openapi_extra=MANAGE)
async def change_folder(
    context: auth.Context,
    who: Security,
    caller: auth.AnyCaller,
    folder_id: uuid.UUID,
    change: schemas.FolderChange,
    response: Response,
    request: Request,
    if_match: IfMatch = None,
) -> schemas.Folder:
    """Rename or move a folder; its content moves with it, and so does what it inherits."""
    async with (
        audited(
            context,
            who,
            "object.moved" if "parent_id" in change.model_fields_set else "object.renamed",
            None,
            caller.address,
        ),
        context.database.transaction() as connection,
    ):
        await access.require(connection, who, "manage", authz.Target.folder(folder_id))
        row = await _locked(connection, folder_id)
        _precondition(row, if_match)
        events: list[Entry] = []
        values: dict[str, object] = {}
        if change.name is not None and change.name != row.name:
            values["name"] = change.name
            events.append(
                entry(
                    who,
                    caller.address,
                    "object.renamed",
                    row.workspace_id,
                    "folder",
                    folder_id,
                    folder_id=row.parent_id,
                )
            )
        if "parent_id" in change.model_fields_set and change.parent_id != row.parent_id:
            target = change.parent_id
            await access.require_place(connection, who, row.workspace_id, target)
            await access.lock_tree(connection, row.workspace_id)
            if target is not None and target in await access.subtree(connection, folder_id):
                raise ConflictError()
            spans = await access.height(connection, folder_id)
            if await access.depth(connection, target) + spans > access.MAX_DEPTH:
                raise ConflictError()
            values["parent_id"] = target
            events.append(
                entry(
                    who,
                    caller.address,
                    "object.moved",
                    row.workspace_id,
                    "folder",
                    folder_id,
                    folder_id=target,
                    previous_folder_id=row.parent_id,
                )
            )
        heard = live.metadata_changes(
            "folder", folder_id, row.workspace_id, row.parent_id, values, "parent_id"
        )
        if values:
            row = await _named(
                connection,
                update(folder)
                .where(folder.c.id == folder_id)
                .values(**values, version=folder.c.version + 1)
                .returning(folder),
            )
            for event in events:
                await audit.record(connection, event, clock=context.clock)
        level = await access.level(connection, who, authz.Target.folder(folder_id))
    await live.publish(request, *heard)
    response.headers["ETag"] = paging.etag(row.version)
    return _folder(row, level)


@router.delete("/{folder_id}", status_code=204, response_class=Response, openapi_extra=MANAGE)
async def delete_folder(
    context: auth.Context,
    who: Security,
    caller: auth.AnyCaller,
    folder_id: uuid.UUID,
    request: Request,
    if_match: IfMatch = None,
) -> Response:
    """Delete an empty folder for good (#63, decision 4)."""
    async with (
        audited(context, who, "object.deleted", None, caller.address),
        context.database.transaction() as connection,
    ):
        await access.require(connection, who, "manage", authz.Target.folder(folder_id))
        row = await _locked(connection, folder_id)
        _precondition(row, if_match)
        child = (
            await connection.execute(select(folder.c.id).where(folder.c.parent_id == folder_id))
        ).first()
        content = (
            await connection.execute(
                select(object_.c.id).where(
                    object_.c.folder_id == folder_id, object_.c.deleted_at.is_(None)
                )
            )
        ).first()
        if child is not None or content is not None:
            raise ConflictError()
        # What is in the recycle bin goes back to the root (#63, decision 4).
        await connection.execute(
            update(object_).where(object_.c.folder_id == folder_id).values(folder_id=None)
        )
        await connection.execute(
            delete(permission).where(
                permission.c.target_type == "folder", permission.c.target_id == folder_id
            )
        )
        await connection.execute(delete(folder).where(folder.c.id == folder_id))
        await audit.record(
            connection,
            entry(
                who,
                caller.address,
                "object.deleted",
                row.workspace_id,
                "folder",
                folder_id,
                folder_id=row.parent_id,
            ),
            clock=context.clock,
        )
    await live.publish(
        request, live.changed("deleted", "folder", folder_id, row.workspace_id, row.parent_id)
    )
    return Response(status_code=204)
