# SPDX-License-Identifier: AGPL-3.0-or-later
"""The decision algorithm of authorization.md, "Decision algorithm", for M1 (#49).

1. No context (deactivated or unknown user, invalid credential): nothing is decided.
2. The target is resolved with its workspace and its ancestor folders; a target that does not
   exist, is deleted, sits in a deleted folder, or lies outside a token's workspace is "not
   found", as is one the caller has no level on at all.
3. The level is the highest of: the role's default in the workspace; grants on the target and its
   ancestor folders, to the user or any of their groups; `manage` for the owner.
   Extension points, added by their own work packages: outside shares (WP-M7-02), restricted
   folders and objects (WP-M7-03), capabilities (WP-M7-01).
4. An action needing a higher level is "forbidden".
5. A token's scope can only narrow: without the action's scope, "forbidden".

A platform administrator gets no level from that flag (NFR-SEC-041).
"""

import uuid
from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import ColumnElement, and_, case, exists, false, literal, or_, select, true
from sqlalchemy.ext.asyncio import AsyncConnection

from datalab_api.authz.context import (
    ALLOW,
    FORBIDDEN,
    LEVEL_RANK,
    NOT_FOUND,
    ROLE_LEVEL,
    Action,
    Decision,
    Level,
    SecurityContext,
    Target,
)
from datalab_api.db.tables import folder, object_, permission

LEVELS: tuple[Level, ...] = ("view", "edit", "manage")


@dataclass(frozen=True)
class Grant:
    principal_id: uuid.UUID
    level: Level


@dataclass(frozen=True)
class Facts:
    """What the decision needs to know of a target."""

    workspace_id: uuid.UUID
    owner_id: uuid.UUID | None
    # Grants on the target and its ancestor folders, to anyone.
    grants: tuple[Grant, ...]


def highest(levels: Iterable[Level | None]) -> Level | None:
    best: Level | None = None
    for level in levels:
        if level is not None and (best is None or LEVEL_RANK[level] > LEVEL_RANK[best]):
            best = level
    return best


def effective_level(
    user_id: uuid.UUID, group_ids: frozenset[uuid.UUID], role: str | None, facts: Facts
) -> Level | None:
    """The caller's level on a target: the highest source, never lowered by another."""
    principals = group_ids | {user_id}
    return highest(
        [
            ROLE_LEVEL[role] if role is not None else None,
            *(grant.level for grant in facts.grants if grant.principal_id in principals),
            "manage" if facts.owner_id == user_id else None,
        ]
    )


def _ancestors(start: ColumnElement[uuid.UUID]) -> object:
    """The folder `start` and its ancestors, as a recursive query of (id, deleted_at)."""
    chain = (
        select(folder.c.id, folder.c.parent_id, folder.c.deleted_at)
        .where(folder.c.id == start)
        # `start` may be a column of the outer query: never a FROM of its own here.
        .correlate_except(folder)
        .cte("ancestors", recursive=True, nesting=True)
    )
    parent = folder.alias("parent")
    # UNION, not UNION ALL: a cycle in the folder graph ends the recursion instead of looping.
    return chain.union(
        select(parent.c.id, parent.c.parent_id, parent.c.deleted_at).join(
            chain, parent.c.id == chain.c.parent_id
        )
    )


async def _facts(connection: AsyncConnection, target: Target) -> Facts | None:
    """The target's facts; None when it does not exist or is deleted, itself or by a folder."""
    if target.kind == "workspace":
        return Facts(target.id, None, ())
    if target.kind == "object":
        found = (
            await connection.execute(
                select(
                    object_.c.workspace_id,
                    object_.c.folder_id,
                    object_.c.owner_id,
                    object_.c.deleted_at,
                ).where(object_.c.id == target.id)
            )
        ).first()
        if found is None or found.deleted_at is not None:
            return None
        workspace_id, start, owner_id = found.workspace_id, found.folder_id, found.owner_id
    else:
        found = (
            await connection.execute(select(folder.c.workspace_id).where(folder.c.id == target.id))
        ).first()
        if found is None:
            return None
        workspace_id, start, owner_id = found.workspace_id, target.id, None
    folders: list[uuid.UUID] = []
    if start is not None:
        chain = _ancestors(literal(start, folder.c.id.type))
        rows = (await connection.execute(select(chain.c.id, chain.c.deleted_at))).all()  # type: ignore[attr-defined]
        if any(row.deleted_at is not None for row in rows):
            return None
        folders = [row.id for row in rows]
    grants = (
        await connection.execute(
            select(permission.c.principal_id, permission.c.level).where(
                permission.c.target_id.in_([target.id, *folders]),
                # A grant counts only in its target's workspace.
                permission.c.workspace_id == workspace_id,
            )
        )
    ).all()
    return Facts(
        workspace_id, owner_id, tuple(Grant(row.principal_id, row.level) for row in grants)
    )


async def level_of(
    connection: AsyncConnection, context: SecurityContext, target: Target
) -> Level | None:
    """The caller's effective level on `target`, within a token's workspace; None when the
    target is not found for them. A token's scopes do not lower it: they narrow actions only."""
    if context.token_workspace_id is not None and target.kind == "workspace":
        if target.id != context.token_workspace_id:
            return None
    facts = await _facts(connection, target)
    if facts is None or context.token_workspace_id not in (None, facts.workspace_id):
        return None
    role = context.roles.get(facts.workspace_id)
    grants = facts.grants if target.kind != "workspace" else ()
    return effective_level(
        context.user_id, context.group_ids, role, Facts(facts.workspace_id, facts.owner_id, grants)
    )


async def decide(
    connection: AsyncConnection, context: SecurityContext, action: Action, target: Target
) -> Decision:
    if context.token_workspace_id is not None and target.kind == "workspace":
        if target.id != context.token_workspace_id:
            return NOT_FOUND
    facts = await _facts(connection, target)
    if facts is None:
        return NOT_FOUND
    if context.token_workspace_id not in (None, facts.workspace_id):
        return NOT_FOUND
    role = context.roles.get(facts.workspace_id)
    grants = facts.grants if target.kind != "workspace" else ()
    level = effective_level(
        context.user_id, context.group_ids, role, Facts(facts.workspace_id, facts.owner_id, grants)
    )
    if level is None:
        return NOT_FOUND
    if LEVEL_RANK[action.level] > LEVEL_RANK[level]:
        return FORBIDDEN
    if context.token_scopes is not None and action.needed_scope not in context.token_scopes:
        return FORBIDDEN
    return ALLOW


def visible(
    context: SecurityContext, level: Level, *, by_scope: bool = True
) -> ColumnElement[bool]:
    """The objects of the `object` table on which the caller has `level`, as a condition for the
    listing query itself; the same sources as `decide`. With `by_scope` False, a token's scopes
    are ignored, as `level_of` ignores them: the caller's level, not what the token may do."""
    needed = LEVEL_RANK[level]
    if by_scope and context.token_scopes is not None:
        scope = "read" if level == "view" else "write"
        if scope not in context.token_scopes:
            return false()
    by_role = [
        workspace_id
        for workspace_id, role in context.roles.items()
        if LEVEL_RANK[ROLE_LEVEL[role]] >= needed
    ]
    enough = [name for name in LEVELS if LEVEL_RANK[name] >= needed]
    chain = _ancestors(object_.c.folder_id)
    in_chain = select(chain.c.id).scalar_subquery()  # type: ignore[attr-defined]
    granted = exists().where(
        permission.c.principal_id.in_(context.principals),
        permission.c.workspace_id == object_.c.workspace_id,
        permission.c.level.in_(enough),
        or_(permission.c.target_id == object_.c.id, permission.c.target_id.in_(in_chain)),
    )
    deleted_folder = exists(
        select(chain.c.id).where(chain.c.deleted_at.is_not(None))  # type: ignore[attr-defined]
    )
    bound = (
        object_.c.workspace_id == context.token_workspace_id
        if context.token_workspace_id is not None
        else true()
    )
    # CASE, so that the folder chain is walked only for an object in a folder, and grants are
    # looked up only when the role and ownership give nothing: the condition is evaluated for
    # every candidate row of a listing or a search.
    in_live_folder = case((object_.c.folder_id.is_(None), true()), else_=~deleted_folder)
    reached = case(
        (or_(object_.c.workspace_id.in_(by_role), object_.c.owner_id == context.user_id), true()),
        else_=granted,
    )
    return and_(object_.c.deleted_at.is_(None), bound, in_live_folder, reached)


def visible_folders(context: SecurityContext, level: Level) -> ColumnElement[bool]:
    """The folders of the `folder` table on which the caller has `level`: the role's default in
    their workspace, or a grant on them or an ancestor (#63, decision 3)."""
    needed = LEVEL_RANK[level]
    if context.token_scopes is not None:
        scope = "read" if level == "view" else "write"
        if scope not in context.token_scopes:
            return false()
    by_role = [
        workspace_id
        for workspace_id, role in context.roles.items()
        if LEVEL_RANK[ROLE_LEVEL[role]] >= needed
    ]
    enough = [name for name in LEVELS if LEVEL_RANK[name] >= needed]
    chain = _ancestors(folder.c.id)
    in_chain = select(chain.c.id).scalar_subquery()  # type: ignore[attr-defined]
    granted = exists().where(
        permission.c.principal_id.in_(context.principals),
        permission.c.workspace_id == folder.c.workspace_id,
        permission.c.level.in_(enough),
        permission.c.target_id.in_(in_chain),
    )
    deleted = exists(
        select(chain.c.id).where(chain.c.deleted_at.is_not(None))  # type: ignore[attr-defined]
    )
    bound = (
        folder.c.workspace_id == context.token_workspace_id
        if context.token_workspace_id is not None
        else true()
    )
    return and_(bound, ~deleted, or_(folder.c.workspace_id.in_(by_role), granted))
