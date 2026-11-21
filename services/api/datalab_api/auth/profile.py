# SPDX-License-Identifier: AGPL-3.0-or-later
"""The signed-in user's profile and sessions (resources.md, "Session and profile"; FR-WS-005,
FR-NAV-006, -007).

- `GET /me`: profile, preferences, workspaces, platform flag.
- `PATCH /me`: display name and preferences; nothing else of the user is writable here.
- `GET /me/sessions`: the user's live sessions, the current one marked.
- `DELETE /me/sessions/{id}`: ends one of them at once (`auth.session_revoked`). Another user's
  session, or one already ended, is not found.
"""

import uuid
from typing import Any

from datalab_common.errors import NotFoundError
from fastapi import APIRouter, Request, Response
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from datalab_api.audit import service as audit
from datalab_api.audit.schemas import Actor, Auth, Entry
from datalab_api.auth import schemas, sessions
from datalab_api.auth.routes import AnyCaller, Context, User, session_ended_event
from datalab_api.authz import service as authz
from datalab_api.db.tables import session as session_table
from datalab_api.db.tables import user as user_table

router = APIRouter(prefix="/api/v1/me", tags=["me"])
PREFERENCES = ("language", "regional_format", "theme", "density")


async def _profile(connection: AsyncConnection, user_id: uuid.UUID) -> schemas.Profile:
    found = (
        await connection.execute(
            select(
                user_table.c.id,
                user_table.c.email,
                user_table.c.display_name,
                user_table.c.is_platform_admin,
                user_table.c.preferences,
            ).where(user_table.c.id == user_id)
        )
    ).one()
    spaces = await authz.memberships(connection, user_id)
    return schemas.Profile(
        id=found.id,
        email=found.email,
        display_name=found.display_name,
        is_platform_admin=found.is_platform_admin,
        preferences=schemas.Preferences.model_validate(
            {name: found.preferences.get(name) for name in PREFERENCES}
        ),
        workspaces=[
            schemas.Workspace.model_validate(
                {
                    "id": item.workspace_id,
                    "name": item.name,
                    "is_personal": item.is_personal,
                    "role": item.role,
                }
            )
            for item in spaces
        ],
    )


@router.get("", openapi_extra=authz.requires("signed in", scope="read"))
async def me(context: Context, user: AnyCaller) -> schemas.Profile:
    """The signed-in user's profile; a personal token needs `read`."""
    async with context.database.transaction() as connection:
        return await _profile(connection, user.user_id)


@router.patch("", openapi_extra=authz.requires("signed in", scope="write"))
async def change_me(
    context: Context, user: AnyCaller, change: schemas.ProfileChange
) -> schemas.Profile:
    """Change the display name or preferences (no audit event: resources.md); a personal token
    needs `write`."""
    given = change.model_dump(exclude_unset=True)
    async with context.database.transaction() as connection:
        current = (
            await connection.execute(
                select(user_table.c.preferences).where(user_table.c.id == user.user_id)
            )
        ).scalar_one()
        preferences: dict[str, Any] = {
            name: value for name, value in current.items() if name in PREFERENCES
        }
        for name in PREFERENCES:
            if name in given:
                if given[name] is None:
                    preferences.pop(name, None)
                else:
                    preferences[name] = given[name]
        values: dict[str, Any] = {"preferences": preferences}
        if given.get("display_name") is not None:
            values["display_name"] = given["display_name"]
        await connection.execute(
            update(user_table).where(user_table.c.id == user.user_id).values(**values)
        )
        return await _profile(connection, user.user_id)


@router.get("/sessions", openapi_extra=authz.requires("signed in", scope=None))
async def my_sessions(context: Context, user: User) -> schemas.Sessions:
    """The user's live sessions (FR-WS-005)."""
    now = context.clock.now()
    async with context.database.transaction() as connection:
        rows = (
            await connection.execute(
                select(session_table)
                .where(
                    session_table.c.user_id == user.session.user_id,
                    session_table.c.revoked_at.is_(None),
                    session_table.c.expires_at > now,
                    session_table.c.last_activity_at > now - context.lifetimes.idle,
                )
                .order_by(session_table.c.last_activity_at.desc())
            )
        ).all()
    return schemas.Sessions(
        items=[
            schemas.Session(
                id=row.id,
                created_at=row.created_at,
                last_activity_at=row.last_activity_at,
                expires_at=row.expires_at,
                address=str(row.address) if row.address is not None else None,
                user_agent=row.user_agent,
                two_factor=row.two_factor,
                current=row.id == user.session.session_id,
            )
            for row in rows
        ]
    )


@router.delete(
    "/sessions/{session_id}",
    status_code=204,
    response_class=Response,
    openapi_extra=authz.requires("signed in", scope=None),
)
async def revoke_my_session(
    context: Context, user: User, session_id: uuid.UUID, request: Request
) -> Response:
    """End one of the user's sessions now (FR-WS-005)."""
    async with context.database.transaction() as connection:
        owner = (
            await connection.execute(
                select(session_table.c.user_id).where(session_table.c.id == session_id)
            )
        ).scalar_one_or_none()
        if owner != user.session.user_id or not await sessions.revoke(
            connection, session_id, now=context.clock.now()
        ):
            raise NotFoundError()
        await audit.record(
            connection,
            Entry(
                event="auth.session_revoked",
                actor=Actor.user(user.session.user_id),
                auth=Auth.session(),
                details={"session_id": session_id, "reason": "user"},
                source_addr=user.address,
            ),
            clock=context.clock,
        )
    await session_ended_event(request, session_id, "revoked")
    return Response(status_code=204)
