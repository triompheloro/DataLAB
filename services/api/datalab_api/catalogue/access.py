# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the catalogue's operations share: decisions that become refusals, and folder trees
(#63, decisions 2 and 3)."""

import uuid
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncConnection

from datalab_api.authz import service as authz
from datalab_api.catalogue.workspaces import RefusedError, UnknownError
from datalab_api.db.tables import folder, workspace

# Levels under the workspace root, the root not counted (#63, decision 2).
MAX_DEPTH: Final = 10


async def require(
    connection: AsyncConnection,
    who: authz.SecurityContext,
    level: authz.Level,
    target: authz.Target,
    *,
    scope: authz.Scope | None = None,
) -> None:
    """Refuse unless the caller has `level` on `target`: not found when they may not know it.
    `scope` is the token scope the request needs, when it is not the level's."""
    decision = await authz.decide(connection, who, authz.Action(level, scope), target)
    if not decision.allowed:
        raise UnknownError() if decision.reason == "not_found" else RefusedError()


async def require_place(
    connection: AsyncConnection,
    who: authz.SecurityContext,
    workspace_id: uuid.UUID,
    folder_id: uuid.UUID | None,
) -> None:
    """Refuse unless the caller may put something in `folder_id` of `workspace_id` (the root
    when None): edit on that folder, or a role of at least editor at the root."""
    if folder_id is None:
        await require(connection, who, "edit", authz.Target.workspace(workspace_id))
        return
    # The folder table is under row-level security: the caller's workspaces first.
    await authz.scope(connection, who)
    found = (
        await connection.execute(select(folder.c.workspace_id).where(folder.c.id == folder_id))
    ).scalar()
    if found != workspace_id:
        raise UnknownError()
    await require(connection, who, "edit", authz.Target.folder(folder_id))


async def lock_tree(connection: AsyncConnection, workspace_id: uuid.UUID) -> None:
    """One change to a workspace's folder tree at a time: two moves checked side by side could
    otherwise make a cycle or pass the depth limit together."""
    await connection.execute(
        select(workspace.c.id).where(workspace.c.id == workspace_id).with_for_update()
    )


async def level(
    connection: AsyncConnection, who: authz.SecurityContext, target: authz.Target
) -> authz.Level:
    """The caller's level on a target they may view (`my_permission`)."""
    found = await authz.level_of(connection, who, target)
    if found is None:
        raise UnknownError()
    return found


def _chain(start: uuid.UUID, *, down: bool) -> Any:
    """The folder `start` with its ancestors (up) or its descendants (down)."""
    tree = (
        select(folder.c.id, folder.c.parent_id)
        .where(folder.c.id == start)
        .cte("tree", recursive=True, nesting=True)
    )
    other = folder.alias("other")
    step = other.c.parent_id == tree.c.id if down else other.c.id == tree.c.parent_id
    # UNION, not UNION ALL: a cycle ends the recursion instead of looping.
    return tree.union(select(other.c.id, other.c.parent_id).join(tree, step))


async def depth(connection: AsyncConnection, folder_id: uuid.UUID | None) -> int:
    """How many levels `folder_id` is under the root: 0 for the root, 1 for a top folder."""
    if folder_id is None:
        return 0
    chain = _chain(folder_id, down=False)
    return len((await connection.execute(select(chain.c.id))).all())


async def subtree(connection: AsyncConnection, folder_id: uuid.UUID) -> list[uuid.UUID]:
    """The folder and all its descendants."""
    chain = _chain(folder_id, down=True)
    return list((await connection.execute(select(chain.c.id))).scalars())


async def height(connection: AsyncConnection, folder_id: uuid.UUID) -> int:
    """How many levels the folder spans with its descendants: 1 for a folder without any."""
    below = await subtree(connection, folder_id)
    levels = 1
    frontier = {folder_id}
    seen = {folder_id}
    while True:
        children = {
            found
            for found in (
                await connection.execute(
                    select(folder.c.id).where(
                        folder.c.parent_id.in_(frontier), folder.c.id.in_(below)
                    )
                )
            ).scalars()
            if found not in seen
        }
        if not children:
            return levels
        levels += 1
        seen |= children
        frontier = children
