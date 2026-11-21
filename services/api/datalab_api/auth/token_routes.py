# SPDX-License-Identifier: AGPL-3.0-or-later
"""The signed-in user's personal API tokens (resources.md, `/me/tokens`; FR-WS-007; #37).

- `GET /me/tokens`: the tokens not revoked, expired ones included, never the value or the hash.
- `POST /me/tokens`: a new token, its value in this answer only (`auth.token_created`). It needs
  a recent authentication; the expiry is required, in the future and at most a year away; the
  scope `admin` is for platform administrators; a workspace must be one the user belongs to.
- `DELETE /me/tokens/{id}`: revokes one of the user's tokens now (`auth.token_revoked`).

Tokens are managed from a session only: a request with a token is refused here (403).
"""

import math
import uuid
from typing import Any

from datalab_common.errors import (
    FieldProblem,
    MalformedRequestError,
    NotFoundError,
    PermissionDeniedError,
)
from fastapi import APIRouter, Response
from sqlalchemy import insert, select, update

from datalab_api.audit import service as audit
from datalab_api.audit.schemas import Actor, Auth, Entry
from datalab_api.auth import schemas, sessions, tokens
from datalab_api.auth.routes import Context, RecentUser, User
from datalab_api.authz import service as authz
from datalab_api.db.tables import api_token

router = APIRouter(prefix="/api/v1/me/tokens", tags=["me"])
# resources.md gives the three operations one row; a token never manages tokens.
CREATE_RECENT = authz.requires("signed in, recent authentication to create", scope=None)


def _token(row: Any) -> schemas.Token:
    return schemas.Token(
        id=row.id,
        name=row.name,
        scopes=list(row.scopes),
        workspace_id=row.workspace_id,
        allowed_range=str(row.allowed_range) if row.allowed_range is not None else None,
        created_at=row.created_at,
        expires_at=row.expires_at,
        last_used_at=row.last_used_at,
    )


@router.get("", openapi_extra=CREATE_RECENT)
async def my_tokens(context: Context, user: User) -> schemas.Tokens:
    """The user's tokens that are not revoked (FR-WS-007)."""
    async with context.database.transaction() as connection:
        rows = (
            await connection.execute(
                select(api_token)
                .where(
                    api_token.c.user_id == user.session.user_id,
                    api_token.c.revoked_at.is_(None),
                )
                .order_by(api_token.c.created_at.desc(), api_token.c.id)
            )
        ).all()
    return schemas.Tokens(items=[_token(row) for row in rows])


@router.post("", status_code=201, openapi_extra=CREATE_RECENT)
async def create_token(
    context: Context, user: RecentUser, wanted: schemas.TokenRequest
) -> schemas.TokenCreated:
    """A new personal token; its value is shown here once (FR-WS-007, NFR-SEC-003)."""
    now = context.clock.now()
    if wanted.expires_at <= now or wanted.expires_at - now > tokens.MAX_LIFETIME:
        raise MalformedRequestError(
            problems=(FieldProblem("/expires_at", "invalid_value", "invalid_value"),)
        )
    scopes = [scope for scope in tokens.SCOPES if scope in wanted.scopes]
    if "admin" in scopes and not user.session.is_platform_admin:
        raise PermissionDeniedError()
    user_id = user.session.user_id
    value = tokens.new_value()
    token_id = uuid.uuid7()
    async with context.database.transaction() as connection:
        if wanted.workspace_id is not None and wanted.workspace_id not in {
            item.workspace_id for item in await authz.memberships(connection, user_id)
        }:
            raise NotFoundError()
        row = (
            await connection.execute(
                insert(api_token)
                .values(
                    id=token_id,
                    user_id=user_id,
                    name=wanted.name,
                    token_hash=sessions.digest(value),
                    scopes=scopes,
                    workspace_id=wanted.workspace_id,
                    allowed_range=str(wanted.allowed_range) if wanted.allowed_range else None,
                    created_at=now,
                    expires_at=wanted.expires_at,
                )
                .returning(api_token)
            )
        ).one()
        await audit.record(
            connection,
            Entry(
                event="auth.token_created",
                actor=Actor.user(user_id),
                auth=Auth.session(),
                details={
                    "token_id": token_id,
                    "scopes": scopes,
                    "expires_in_days": math.ceil((wanted.expires_at - now).total_seconds() / 86400),
                },
                source_addr=user.address,
            ),
            clock=context.clock,
        )
    return schemas.TokenCreated(**_token(row).model_dump(), value=value)


@router.delete("/{token_id}", status_code=204, response_class=Response, openapi_extra=CREATE_RECENT)
async def revoke_token(context: Context, user: User, token_id: uuid.UUID) -> Response:
    """Revoke one of the user's tokens now (FR-WS-007)."""
    async with context.database.transaction() as connection:
        revoked = (
            await connection.execute(
                update(api_token)
                .where(
                    api_token.c.id == token_id,
                    api_token.c.user_id == user.session.user_id,
                    api_token.c.revoked_at.is_(None),
                )
                .values(revoked_at=context.clock.now())
                .returning(api_token.c.id)
            )
        ).first()
        if revoked is None:
            raise NotFoundError()
        await audit.record(
            connection,
            Entry(
                event="auth.token_revoked",
                actor=Actor.user(user.session.user_id),
                auth=Auth.session(),
                details={"token_id": token_id},
                source_addr=user.address,
            ),
            clock=context.clock,
        )
    return Response(status_code=204)
