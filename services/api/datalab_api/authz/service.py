# SPDX-License-Identifier: AGPL-3.0-or-later
"""The authz module's functions for other modules (repository.md, "Module boundaries").

Only what exists so far: the personal workspace of a new account (FR-WS-024), created with the
account by the auth module, and the workspaces a user belongs to, for their profile. The
authorisation core comes with WP-M1-11.
"""

import uuid
from dataclasses import dataclass

from sqlalchemy import insert, or_, select
from sqlalchemy.ext.asyncio import AsyncConnection

from datalab_api.db.tables import group_member, workspace, workspace_member


async def create_personal_workspace(
    connection: AsyncConnection, user_id: uuid.UUID, name: str
) -> uuid.UUID:
    """A personal workspace administered by its user, in the caller's transaction. Its content
    rules are WP-M1-12's."""
    workspace_id = uuid.uuid7()
    await connection.execute(insert(workspace).values(id=workspace_id, name=name, is_personal=True))
    await connection.execute(
        insert(workspace_member).values(
            workspace_id=workspace_id,
            principal_id=user_id,
            principal_type="user",
            role="administrator",
        )
    )
    return workspace_id


@dataclass(frozen=True)
class Membership:
    workspace_id: uuid.UUID
    name: str
    is_personal: bool
    role: str


ROLE_RANK = {"viewer": 0, "editor": 1, "administrator": 2}


async def memberships(connection: AsyncConnection, user_id: uuid.UUID) -> list[Membership]:
    """The workspaces a user belongs to, directly or through a group, with their highest role."""
    groups = select(group_member.c.group_id).where(group_member.c.user_id == user_id)
    rows = (
        await connection.execute(
            select(
                workspace.c.id, workspace.c.name, workspace.c.is_personal, workspace_member.c.role
            )
            .join(workspace_member, workspace_member.c.workspace_id == workspace.c.id)
            .where(
                or_(
                    (workspace_member.c.principal_type == "user")
                    & (workspace_member.c.principal_id == user_id),
                    (workspace_member.c.principal_type == "group")
                    & workspace_member.c.principal_id.in_(groups),
                )
            )
        )
    ).all()
    best: dict[uuid.UUID, Membership] = {}
    for row in rows:
        found = best.get(row.id)
        if found is None or ROLE_RANK[row.role] > ROLE_RANK[found.role]:
            best[row.id] = Membership(row.id, row.name, row.is_personal, row.role)
    return sorted(
        best.values(), key=lambda item: (not item.is_personal, item.name.lower(), item.workspace_id)
    )
