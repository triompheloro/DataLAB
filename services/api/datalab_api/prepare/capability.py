# SPDX-License-Identifier: AGPL-3.0-or-later
"""The `connection.use` capability (authorization.md, "Capabilities"; FR-PREP-009).

Using a connection (testing it, browsing it, previewing it) is separate from seeing it and from
the datasets built on it. Workspace administrators hold it by default; nobody else does. A grant in
`workspace_permission` gives it to a role, a user or a group, for every connection of the workspace
or for one; a refusal (`allowed` false) that applies to the caller takes it away, even from an
administrator. The capabilities as a whole (the permissions tab) are WP-M7-01's: this reads the
same table.
"""

import uuid
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncConnection

from datalab_api.authz import service as authz
from datalab_api.db.tables import workspace_permission

CAPABILITY: Final = "connection.use"
DEFAULT_ROLES: Final = frozenset({"administrator"})


def _applies(row: Any, who: authz.SecurityContext, role: str | None) -> bool:
    if row.principal_type == "role":
        return role is not None and row.role == role
    if row.principal_type == "user":
        return bool(row.principal_id == who.user_id)
    return bool(row.principal_id in who.group_ids)


async def may_use(
    connection: AsyncConnection,
    who: authz.SecurityContext,
    workspace_id: uuid.UUID,
    connection_id: uuid.UUID,
) -> bool:
    await authz.scope(connection, who)
    rows = (
        await connection.execute(
            select(workspace_permission).where(
                workspace_permission.c.workspace_id == workspace_id,
                workspace_permission.c.capability == CAPABILITY,
                workspace_permission.c.scope_id.in_([connection_id])
                | workspace_permission.c.scope_id.is_(None),
            )
        )
    ).all()
    role = who.roles.get(workspace_id)
    applying = [row for row in rows if _applies(row, who, role)]
    if any(not row.allowed for row in applying):
        return False
    return any(row.allowed for row in applying) or role in DEFAULT_ROLES
