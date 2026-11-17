# SPDX-License-Identifier: AGPL-3.0-or-later
"""The authz module's functions for other modules (repository.md, "Module boundaries").

Only what exists so far: the personal workspace of a new account (FR-WS-024), created with the
account by the auth module. The authorisation core comes with WP-M1-11.
"""

import uuid

from sqlalchemy import insert
from sqlalchemy.ext.asyncio import AsyncConnection

from datalab_api.db.tables import workspace, workspace_member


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
