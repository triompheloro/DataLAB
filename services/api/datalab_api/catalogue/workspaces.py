# SPDX-License-Identifier: AGPL-3.0-or-later
"""Workspaces (resources.md, "Workspaces"; FR-WS-022, -024; #57).

- `GET /workspaces`: the workspaces the caller belongs to, by a role of their own or of a group,
  in order of creation, by pages. A personal workspace is its user's only: nobody else has a role
  in it, platform administrators included (FR-WS-024, NFR-SEC-041).
- `GET /workspaces/{id}`: one of them; any other answers 404 (authorization.md).
- `POST /workspaces`: a new workspace whose creator is its administrator (`workspace.created`).
  Who may create is the platform setting `workspace_creation`: `everyone`, or `platform_admins`
  (the default). It accepts `Idempotency-Key`.
- `PATCH /workspaces/{id}`: name and description, by its administrators (`settings.changed`, one
  per field changed).
- `DELETE /workspaces/{id}`: by its administrators after a recent authentication
  (`workspace.deleted`); everything in it goes with it.
- `PATCH` and `DELETE` accept `If-Match`: a stale one answers 412 with the current `ETag`
  (#57, decision 8). A personal workspace is neither renamed nor deleted (403, decision 10).

A token bound to a workspace reaches that workspace only, and creates none.
"""

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Any, Final

from datalab_common.errors import (
    FieldProblem,
    MalformedRequestError,
    NotAuthenticatedError,
    NotFoundError,
    PermissionDeniedError,
    PreconditionFailedError,
)
from fastapi import APIRouter, Depends, Header, Response
from fastapi.responses import JSONResponse
from sqlalchemy import delete, insert, select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from datalab_api.audit import service as audit
from datalab_api.audit.schemas import Actor, Entry
from datalab_api.auth import service as auth
from datalab_api.authz import service as authz
from datalab_api.catalogue import idempotency, paging, schemas
from datalab_api.db.tables import platform_setting, workspace, workspace_member

router = APIRouter(prefix="/api/v1/workspaces", tags=["workspaces"])
CREATION_SETTING: Final = "workspace_creation"
CREATION_DEFAULT: Final = "platform_admins"


async def security(context: auth.Context, caller: auth.AnyCaller) -> authz.SecurityContext:
    """The security context of the request; a user deactivated since is not authenticated."""
    async with context.database.transaction() as connection:
        found = await authz.context_for(
            connection,
            user_id=caller.user_id,
            auth=caller.auth,
            token_scopes=caller.api_token.scopes if caller.api_token else None,
            token_workspace_id=caller.api_token.workspace_id if caller.api_token else None,
        )
    if found is None:
        raise NotAuthenticatedError()
    return found


Security = Annotated[authz.SecurityContext, Depends(security)]


class RefusedError(PermissionDeniedError):
    """A refusal of an audited action to a caller who may know the workspace."""


class UnknownError(NotFoundError):
    """A refusal of an audited action on a workspace the caller may not know."""


@asynccontextmanager
async def refusals_audited(
    context: auth.Authentication,
    who: authz.SecurityContext,
    event: str,
    workspace_id: uuid.UUID | None,
    address: str | None,
) -> AsyncIterator[None]:
    """Record a refused attempt at `event` (audit.md, "Denied attempts"), after the request's
    transaction has ended; the workspace is named only to a caller who may know it."""
    try:
        yield
    except (RefusedError, UnknownError) as error:
        await audit.record_refused(
            context.database,
            Entry(
                event=event,
                actor=Actor.user(who.user_id),
                auth=who.auth,
                outcome="denied",
                workspace_id=workspace_id if isinstance(error, RefusedError) else None,
                source_addr=address,
            ),
        )
        raise


def _roles(who: authz.SecurityContext) -> dict[uuid.UUID, str]:
    """The caller's roles, within a token's workspace."""
    return {
        workspace_id: role
        for workspace_id, role in who.roles.items()
        if who.token_workspace_id in (None, workspace_id)
    }


def _workspace(row: Any, role: str) -> schemas.WorkspaceDetails:
    return schemas.WorkspaceDetails(
        id=row.id,
        name=row.name,
        description=row.description,
        is_personal=row.is_personal,
        my_role=role,  # type: ignore[arg-type]
        etag=paging.etag(row.version),
    )


async def _may_create(connection: AsyncConnection, who: authz.SecurityContext) -> bool:
    found = (
        await connection.execute(
            select(platform_setting.c.value).where(platform_setting.c.name == CREATION_SETTING)
        )
    ).scalar()
    setting = found if found in ("everyone", "platform_admins") else CREATION_DEFAULT
    return who.token_workspace_id is None and (setting == "everyone" or who.is_platform_admin)


@router.get(
    "",
    response_model_exclude_none=True,
    openapi_extra=authz.requires("member", scope="read"),
)
async def list_workspaces(
    context: auth.Context,
    who: Security,
    limit: paging.Limit = paging.DEFAULT_LIMIT,
    cursor: paging.Cursor = None,
) -> schemas.Workspaces:
    """The workspaces the caller belongs to (FR-WS-023, -024)."""
    after = paging.decode_cursor(cursor)
    roles = _roles(who)
    query = select(workspace).where(workspace.c.id.in_(roles)).order_by(workspace.c.id)
    if after is not None:
        query = query.where(workspace.c.id > after)
    async with context.database.transaction() as connection:
        rows = (await connection.execute(query.limit(limit + 1))).all()
    page = rows[:limit]
    more = len(rows) > limit
    return schemas.Workspaces(
        items=[_workspace(row, roles[row.id]) for row in page],
        next_cursor=paging.encode_cursor(page[-1].id) if more else None,
    )


@router.get(
    "/{workspace_id}",
    response_model_exclude_none=True,
    openapi_extra=authz.requires("member", scope="read"),
)
async def get_workspace(
    context: auth.Context, who: Security, workspace_id: uuid.UUID, response: Response
) -> schemas.WorkspaceDetails:
    """One workspace the caller belongs to; any other is not found."""
    role = _roles(who).get(workspace_id)
    if role is None:
        raise NotFoundError()
    async with context.database.transaction() as connection:
        row = (
            await connection.execute(select(workspace).where(workspace.c.id == workspace_id))
        ).one()
    found = _workspace(row, role)
    response.headers["ETag"] = found.etag
    return found


IfMatch = Annotated[str | None, Header(alias="If-Match", max_length=64)]


async def administered(
    connection: AsyncConnection, who: authz.SecurityContext, workspace_id: uuid.UUID
) -> Any:
    """The workspace row, locked for the change; 404 to a non-member, 403 to a member who does not
    administer it."""
    role = _roles(who).get(workspace_id)
    if role is None:
        raise UnknownError()
    if role != "administrator":
        raise RefusedError()
    return (
        await connection.execute(
            select(workspace).where(workspace.c.id == workspace_id).with_for_update()
        )
    ).one()


def _precondition(row: Any, if_match: str | None) -> None:
    if if_match is not None and if_match != paging.etag(row.version):
        raise PreconditionFailedError(headers={"ETag": paging.etag(row.version)})


@router.post(
    "",
    status_code=201,
    response_model_exclude_none=True,
    openapi_extra=authz.requires("allowed to create", scope="write"),
)
async def create_workspace(
    context: auth.Context,
    who: Security,
    caller: auth.AnyCaller,
    wanted: schemas.WorkspaceRequest,
    response: Response,
    key: idempotency.Key = None,
) -> Any:
    """A new workspace; its creator becomes its administrator (FR-WS-022)."""
    workspace_id = uuid.uuid7()
    async with (
        refusals_audited(context, who, "workspace.created", None, caller.address),
        context.database.transaction() as connection,
    ):
        if not await _may_create(connection, who):
            raise RefusedError()
        if key is not None:
            request = idempotency.digest("POST", router.prefix, wanted.model_dump())
            replay = await idempotency.claim(
                connection, user_id=who.user_id, key=key, request=request, now=context.clock.now()
            )
            if replay is not None:
                return JSONResponse(replay.body, replay.status, headers=replay.headers)
        row = (
            await connection.execute(
                insert(workspace)
                .values(id=workspace_id, name=wanted.name, description=wanted.description)
                .returning(workspace)
            )
        ).one()
        await connection.execute(
            insert(workspace_member).values(
                workspace_id=workspace_id,
                principal_id=who.user_id,
                principal_type="user",
                role="administrator",
            )
        )
        found = _workspace(row, "administrator")
        headers = {"Location": f"/api/v1/workspaces/{workspace_id}", "ETag": found.etag}
        if key is not None:
            answer = idempotency.Replay(201, found.model_dump(mode="json"), headers)
            await idempotency.complete(connection, user_id=who.user_id, key=key, answer=answer)
        # Last before the commit (audit/service.py).
        await audit.record(
            connection,
            Entry(
                event="workspace.created",
                actor=Actor.user(who.user_id),
                auth=who.auth,
                workspace_id=workspace_id,
                details={"is_personal": False},
                source_addr=caller.address,
            ),
            clock=context.clock,
        )
    response.headers.update(headers)
    return found


@router.patch(
    "/{workspace_id}",
    response_model_exclude_none=True,
    openapi_extra=authz.requires("workspace admin", scope="write"),
)
async def change_workspace(
    context: auth.Context,
    who: Security,
    caller: auth.AnyCaller,
    workspace_id: uuid.UUID,
    change: schemas.WorkspaceChange,
    response: Response,
    if_match: IfMatch = None,
) -> schemas.WorkspaceDetails:
    """Rename a workspace or change its description."""
    given = change.model_dump(exclude_unset=True)
    if "name" in given and given["name"] is None:
        raise MalformedRequestError(
            problems=(FieldProblem("/name", "invalid_value", "invalid_value"),)
        )
    if given.get("description", "") is None:
        given["description"] = ""
    async with (
        refusals_audited(context, who, "settings.changed", workspace_id, caller.address),
        context.database.transaction() as connection,
    ):
        row = await administered(connection, who, workspace_id)
        _precondition(row, if_match)
        if row.is_personal and given.get("name", row.name) != row.name:
            raise RefusedError()
        changed = {name: value for name, value in given.items() if getattr(row, name) != value}
        if changed:
            row = (
                await connection.execute(
                    update(workspace)
                    .where(workspace.c.id == workspace_id)
                    .values(**changed, version=workspace.c.version + 1)
                    .returning(workspace)
                )
            ).one()
        for name in sorted(changed):
            await audit.record(
                connection,
                Entry(
                    event="settings.changed",
                    actor=Actor.user(who.user_id),
                    auth=who.auth,
                    workspace_id=workspace_id,
                    details={"setting": f"workspace.{name}"},
                    source_addr=caller.address,
                ),
                clock=context.clock,
            )
    found = _workspace(row, "administrator")
    response.headers["ETag"] = found.etag
    return found


@router.delete(
    "/{workspace_id}",
    status_code=204,
    response_class=Response,
    openapi_extra=authz.requires("workspace admin, recent authentication", scope=None),
)
async def delete_workspace(
    context: auth.Context,
    who: Security,
    user: auth.RecentUser,
    workspace_id: uuid.UUID,
    if_match: IfMatch = None,
) -> Response:
    """Delete a workspace and everything in it."""
    async with (
        refusals_audited(context, who, "workspace.deleted", workspace_id, user.address),
        context.database.transaction() as connection,
    ):
        row = await administered(connection, who, workspace_id)
        _precondition(row, if_match)
        if row.is_personal:
            raise RefusedError()
        await connection.execute(delete(workspace).where(workspace.c.id == workspace_id))
        await audit.record(
            connection,
            Entry(
                event="workspace.deleted",
                actor=Actor.user(who.user_id),
                auth=who.auth,
                workspace_id=workspace_id,
                details={"is_personal": False},
                source_addr=user.address,
            ),
            clock=context.clock,
        )
    return Response(status_code=204)
