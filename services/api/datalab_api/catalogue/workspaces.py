# SPDX-License-Identifier: AGPL-3.0-or-later
"""Workspaces (resources.md, "Workspaces"; FR-WS-022, -024; #57).

- `GET /workspaces`: the workspaces the caller belongs to, by a role of their own or of a group,
  in order of creation, by pages. A personal workspace is its user's only: nobody else has a role
  in it, platform administrators included (FR-WS-024, NFR-SEC-041).
- `GET /workspaces/{id}`: one of them; any other answers 404 (authorization.md).
- `POST /workspaces`: a new workspace whose creator is its administrator (`workspace.created`).
  Who may create is the platform setting `workspace_creation`: `everyone`, or `platform_admins`
  (the default).

A token bound to a workspace reaches that workspace only, and creates none.
"""

import uuid
from typing import Annotated, Any, Final

from datalab_common.errors import NotAuthenticatedError, NotFoundError, PermissionDeniedError
from fastapi import APIRouter, Depends, Response
from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncConnection

from datalab_api.audit import service as audit
from datalab_api.audit.schemas import Actor, Entry
from datalab_api.auth import service as auth
from datalab_api.authz import service as authz
from datalab_api.catalogue import paging, schemas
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


def _roles(who: authz.SecurityContext) -> dict[uuid.UUID, str]:
    """The caller's roles, within a token's workspace."""
    return {
        workspace_id: role
        for workspace_id, role in who.roles.items()
        if who.token_workspace_id in (None, workspace_id)
    }


def _workspace(row: Any, role: str) -> schemas.Workspace:
    return schemas.Workspace(
        id=row.id,
        name=row.name,
        description=row.description,
        is_personal=row.is_personal,
        default_theme=row.default_theme,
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
) -> schemas.Workspace:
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
) -> schemas.Workspace:
    """A new workspace; its creator becomes its administrator (FR-WS-022)."""
    workspace_id = uuid.uuid7()
    async with context.database.transaction() as connection:
        if not await _may_create(connection, who):
            raise PermissionDeniedError()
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
    found = _workspace(row, "administrator")
    response.headers["Location"] = f"/api/v1/workspaces/{workspace_id}"
    response.headers["ETag"] = found.etag
    return found
