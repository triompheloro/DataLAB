# SPDX-License-Identifier: AGPL-3.0-or-later
"""The authz module's functions for other modules (repository.md, "Module boundaries").

- The authorisation core (authorization.md, "Decision algorithm"; #49): `context_for` builds the
  security context of a request, `decide` answers one action on one target, `check` turns a
  refusal into the API's answer (404 when the target may not be known, 403 otherwise) and audits
  it, `visible` filters a listing query with the same rules.
- The personal workspace of a new account (FR-WS-024), and the workspaces a user belongs to.
"""

import uuid
from dataclasses import dataclass

from datalab_common.clock import Clock
from datalab_common.database import Database
from datalab_common.errors import NotFoundError, PermissionDeniedError
from sqlalchemy import ColumnElement, func, insert, or_, select
from sqlalchemy.ext.asyncio import AsyncConnection

from datalab_api.audit import service as audit
from datalab_api.audit.schemas import Actor, Auth, Entry
from datalab_api.authz import decide as core
from datalab_api.authz.context import (
    Action,
    Decision,
    Level,
    Role,
    Scope,
    SecurityContext,
    Target,
    build,
)
from datalab_api.authz.declare import UndeclaredRouteError, check_declared, declared, requires
from datalab_api.db.tables import (
    group_member,
    object_,
    permission,
    user,
    user_attribute,
    workspace,
    workspace_member,
)

__all__ = [
    "Action",
    "Decision",
    "Level",
    "Membership",
    "Scope",
    "SecurityContext",
    "Target",
    "UndeclaredRouteError",
    "check",
    "check_declared",
    "context_for",
    "create_personal_workspace",
    "decide",
    "declared",
    "level_of",
    "memberships",
    "requires",
    "scope",
    "scope_owner",
    "scope_system",
    "visible",
    "visible_folders",
]

# The transaction settings of the row-level security policies (migration 0007).
WORKSPACES_SETTING = "datalab.workspaces"
ALL_SETTING = "datalab.all_workspaces"


async def _set(connection: AsyncConnection, name: str, value: str) -> None:
    # Transaction-local: the setting ends with the transaction.
    await connection.execute(select(func.set_config(name, value, True)))


async def scope_owner(connection: AsyncConnection, owner_id: uuid.UUID) -> None:
    """Scope this transaction to the workspaces where `owner_id` owns objects. For a platform
    administrator's reassignment of that user's objects only (#57, decisions 14 and 16)."""
    await _set(connection, ALL_SETTING, "on")
    owned = sorted(
        str(found)
        for found in (
            await connection.execute(
                select(object_.c.workspace_id).where(object_.c.owner_id == owner_id).distinct()
            )
        ).scalars()
    )
    await _set(connection, ALL_SETTING, "off")
    await _set(connection, WORKSPACES_SETTING, ",".join(owned))


async def scope_system(connection: AsyncConnection) -> None:
    """Open every workspace to this transaction: for the recycle bin's purge only, a task of the
    platform with no caller (#63, decision 10)."""
    await _set(connection, ALL_SETTING, "on")


async def scope(connection: AsyncConnection, context: SecurityContext) -> None:
    """Scope this transaction's rows to the workspaces the caller can reach (#49, decision 13)."""
    await _set(connection, ALL_SETTING, "off")
    await _set(connection, WORKSPACES_SETTING, ",".join(sorted(map(str, context.workspaces))))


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


async def context_for(
    connection: AsyncConnection,
    *,
    user_id: uuid.UUID,
    auth: Auth,
    token_scopes: frozenset[str] | None = None,
    token_workspace_id: uuid.UUID | None = None,
) -> SecurityContext | None:
    """The security context of an authenticated caller; None for a user who is not active.

    A token caller is a platform administrator only if the user is one and the token has the
    `admin` scope (#39, #49)."""
    found = (
        await connection.execute(
            select(user.c.status, user.c.is_platform_admin).where(user.c.id == user_id)
        )
    ).first()
    if found is None or found.status != "active":
        return None
    groups = frozenset(
        (
            await connection.execute(
                select(group_member.c.group_id).where(group_member.c.user_id == user_id)
            )
        ).scalars()
    )
    attributes = {
        row.name: row.value
        for row in await connection.execute(
            select(user_attribute.c.name, user_attribute.c.value).where(
                user_attribute.c.user_id == user_id
            )
        )
    }
    roles: dict[uuid.UUID, Role] = {
        item.workspace_id: item.role  # type: ignore[misc]
        for item in await memberships(connection, user_id)
    }
    # The workspaces of grants to the user or their groups, and of the objects the user owns
    # (ownership gives `manage`, authorization.md "Rules"): authz reads them across workspaces,
    # and closes that view before anything else runs in the transaction.
    await _set(connection, ALL_SETTING, "on")
    granted = set(
        (
            await connection.execute(
                select(permission.c.workspace_id)
                .where(permission.c.principal_id.in_(groups | {user_id}))
                .union(select(object_.c.workspace_id).where(object_.c.owner_id == user_id))
            )
        ).scalars()
    )
    await _set(connection, ALL_SETTING, "off")
    reachable = frozenset(roles) | granted
    if token_workspace_id is not None:
        reachable &= {token_workspace_id}
    admin = found.is_platform_admin and (token_scopes is None or "admin" in token_scopes)
    return build(
        user_id=user_id,
        group_ids=groups,
        is_platform_admin=admin,
        roles=roles,
        workspaces=reachable,
        auth=auth,
        attributes=attributes,
        token_scopes=token_scopes,
        token_workspace_id=token_workspace_id,
    )


async def decide(
    connection: AsyncConnection, context: SecurityContext, action: Action, target: Target
) -> Decision:
    """Whether the caller may do `action` on `target` (authorization.md, "Decision algorithm");
    it scopes the transaction to the caller's workspaces."""
    await scope(connection, context)
    return await core.decide(connection, context, action, target)


async def check(
    database: Database,
    context: SecurityContext,
    action: Action,
    target: Target,
    *,
    clock: Clock,
    source_addr: str | None = None,
) -> None:
    """Decide in a transaction of its own; on a refusal, record it when the action is in the
    audit catalogue, and raise 404 (the target may not be known) or 403."""
    async with database.transaction() as connection:
        decision = await decide(connection, context, action, target)
    if decision.allowed:
        return
    if action.event is not None:
        await audit.record_refused(
            database,
            Entry(
                event=action.event,
                actor=Actor.user(context.user_id),
                auth=context.auth,
                outcome="denied",
                details={"target_id": target.id, "target_type": target.kind},
                source_addr=source_addr,
            ),
        )
    raise NotFoundError() if decision.reason == "not_found" else PermissionDeniedError()


async def level_of(
    connection: AsyncConnection, context: SecurityContext, target: Target
) -> Level | None:
    """The caller's effective level on `target` (`my_permission`, conventions.md, "Resource
    shape"); None when it is not found for them. It scopes the transaction first."""
    await scope(connection, context)
    return await core.level_of(connection, context, target)


def visible_folders(context: SecurityContext, level: Level) -> ColumnElement[bool]:
    """A condition on the `folder` table: the folders the caller has `level` on (#63)."""
    return core.visible_folders(context, level)


def visible(
    context: SecurityContext, level: Level, *, by_scope: bool = True
) -> ColumnElement[bool]:
    """A condition on the `object` table: the objects the caller has `level` on. The listing's
    transaction is scoped first (`scope`). `by_scope=False` gives the level regardless of a
    token's scopes, for `my_permission`, as `level_of` does."""
    return core.visible(context, level, by_scope=by_scope)
