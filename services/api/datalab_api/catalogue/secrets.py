# SPDX-License-Identifier: AGPL-3.0-or-later
"""Workspace secrets (resources.md, "Workspaces"; FR-NB-046; #57, decision 12).

- `GET …/secrets`: names and dates, never a value.
- `PUT …/secrets/{name}`: store or replace a value, sealed by the secrets envelope for the
  workspace (`secret.created`, `secret.replaced`).
- `DELETE …/secrets/{name}`: remove it (`secret.deleted`).

`secret.manage` is held by editors and administrators until capabilities exist (decision 5).
Values are read only from inside a sandbox (WP-M5-03).
"""

import uuid
from typing import Annotated, Any

from datalab_common import envelope
from datalab_common.config import SecretValue
from datalab_common.errors import NotFoundError, ServiceUnavailableError
from fastapi import APIRouter, Path, Request, Response
from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from datalab_api.audit import service as audit
from datalab_api.audit.schemas import Actor, Entry
from datalab_api.auth import service as auth
from datalab_api.authz import service as authz
from datalab_api.catalogue import paging, schemas
from datalab_api.catalogue.workspaces import (
    RefusedError,
    Security,
    UnknownError,
    _roles,
    refusals_audited,
)
from datalab_api.db import encryption
from datalab_api.db.tables import secret, workspace

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}/secrets", tags=["workspaces"])
Name = Annotated[str, Path(pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,99}$")]
MANAGERS = frozenset({"editor", "administrator"})


def _may_manage(who: authz.SecurityContext, workspace_id: uuid.UUID) -> None:
    role = _roles(who).get(workspace_id)
    if role is None:
        raise UnknownError()
    if role not in MANAGERS:
        raise RefusedError()


def _masters(request: Request) -> envelope.MasterKeys:
    found: envelope.MasterKeys | None = getattr(request.app.state, "masters", None)
    if found is None:
        raise ServiceUnavailableError()
    return found


async def _scoped(connection: AsyncConnection, who: authz.SecurityContext) -> None:
    # The secret table is under row-level security (migration 0007).
    await authz.scope(connection, who)


def _secret(row: Any) -> schemas.Secret:
    return schemas.Secret(name=row.name, created_at=row.created_at, updated_at=row.updated_at)


@router.get(
    "",
    response_model_exclude_none=True,
    openapi_extra=authz.requires("secret.manage", scope="read"),
)
async def list_secrets(
    context: auth.Context,
    who: Security,
    workspace_id: uuid.UUID,
    limit: paging.Limit = paging.DEFAULT_LIMIT,
    cursor: paging.Cursor = None,
) -> schemas.Secrets:
    """The names and dates of a workspace's secrets (FR-NB-046)."""
    _may_manage(who, workspace_id)
    after = paging.decode_cursor(cursor)
    query = select(secret).where(secret.c.workspace_id == workspace_id).order_by(secret.c.id)
    if after is not None:
        query = query.where(secret.c.id > after)
    async with context.database.transaction() as connection:
        await _scoped(connection, who)
        rows = (await connection.execute(query.limit(limit + 1))).all()
    page = rows[:limit]
    return schemas.Secrets(
        items=[_secret(row) for row in page],
        next_cursor=paging.encode_cursor(page[-1].id) if len(rows) > limit else None,
    )


@router.put(
    "/{name}",
    response_model_exclude_none=True,
    openapi_extra=authz.requires("secret.manage", scope="write"),
)
async def put_secret(
    context: auth.Context,
    who: Security,
    caller: auth.AnyCaller,
    request: Request,
    workspace_id: uuid.UUID,
    name: Name,
    wanted: schemas.SecretRequest,
) -> schemas.Secret:
    """Store a secret, or replace its value (FR-NB-046)."""
    value = SecretValue(wanted.value)
    async with (
        refusals_audited(context, who, "secret.created", workspace_id, caller.address),
        context.database.transaction() as connection,
    ):
        _may_manage(who, workspace_id)
        masters = _masters(request)
        await _scoped(connection, who)
        # One writer at a time per workspace: two first writes of a name cannot both insert.
        await connection.execute(
            select(workspace.c.id).where(workspace.c.id == workspace_id).with_for_update()
        )
        sealer = envelope.Envelope(masters, encryption.DatabaseKeys(connection))
        scope = envelope.Scope(workspace_id)
        existing = (
            await connection.execute(
                select(secret.c.id)
                .where(secret.c.workspace_id == workspace_id, secret.c.name == name)
                .with_for_update()
            )
        ).scalar()
        if existing is None:
            record = uuid.uuid7()
            sealed = await sealer.encrypt(scope, "value_enc", record, value)
            row = (
                await connection.execute(
                    insert(secret)
                    .values(id=record, workspace_id=workspace_id, name=name, value_enc=sealed)
                    .returning(secret)
                )
            ).one()
            event = "secret.created"
        else:
            record = existing
            sealed = await sealer.encrypt(scope, "value_enc", record, value)
            row = (
                await connection.execute(
                    update(secret)
                    .where(secret.c.id == record)
                    .values(value_enc=sealed, updated_at=func.now())
                    .returning(secret)
                )
            ).one()
            event = "secret.replaced"
        await audit.record(
            connection,
            Entry(
                event=event,
                actor=Actor.user(who.user_id),
                auth=who.auth,
                workspace_id=workspace_id,
                details={"secret_id": record},
                source_addr=caller.address,
            ),
            clock=context.clock,
        )
    return _secret(row)


@router.delete(
    "/{name}",
    status_code=204,
    response_class=Response,
    openapi_extra=authz.requires("secret.manage", scope="write"),
)
async def delete_secret(
    context: auth.Context,
    who: Security,
    caller: auth.AnyCaller,
    workspace_id: uuid.UUID,
    name: Name,
) -> Response:
    """Remove a secret (FR-NB-046)."""
    async with (
        refusals_audited(context, who, "secret.deleted", workspace_id, caller.address),
        context.database.transaction() as connection,
    ):
        _may_manage(who, workspace_id)
        await _scoped(connection, who)
        record = (
            await connection.execute(
                delete(secret)
                .where(secret.c.workspace_id == workspace_id, secret.c.name == name)
                .returning(secret.c.id)
            )
        ).scalar()
        if record is None:
            raise NotFoundError()
        await audit.record(
            connection,
            Entry(
                event="secret.deleted",
                actor=Actor.user(who.user_id),
                auth=who.auth,
                workspace_id=workspace_id,
                details={"secret_id": record},
                source_addr=caller.address,
            ),
            clock=context.clock,
        )
    return Response(status_code=204)
