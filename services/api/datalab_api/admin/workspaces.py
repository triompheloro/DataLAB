# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every workspace, for platform administrators (resources.md, "Platform administration",
`GET /admin/workspaces`; WP-M1-32, #126).

Each workspace comes with its administrators (people and groups with that role) and its number
of members, never with any folder or object: a platform administrator has no implicit access to
workspace data (NFR-SEC-041). Usage and quotas come with FR-WS-025 and -026 (M7).
"""

import uuid
from collections import defaultdict

from fastapi import APIRouter
from sqlalchemy import func, literal, select

from datalab_api.admin import schemas
from datalab_api.admin.users import PLATFORM, Admin, _platform_only
from datalab_api.auth import service as auth
from datalab_api.catalogue import service as catalogue
from datalab_api.db.tables import group, user, workspace, workspace_member

router = APIRouter(prefix="/api/v1/admin/workspaces", tags=["platform administration"])


@router.get("", openapi_extra=PLATFORM)
async def list_all_workspaces(
    context: auth.Context,
    who: Admin,
    limit: catalogue.Limit = catalogue.DEFAULT_LIMIT,
    cursor: catalogue.Cursor = None,
) -> schemas.AdminWorkspaces:
    """All workspaces with their administrators and member count; no content."""
    _platform_only(who)
    after = catalogue.decode_cursor(cursor)
    query = select(workspace.c.id, workspace.c.name, workspace.c.is_personal).order_by(
        workspace.c.id
    )
    if after is not None:
        query = query.where(workspace.c.id > after)
    async with context.database.transaction() as connection:
        rows = (await connection.execute(query.limit(limit + 1))).all()
        page = rows[:limit]
        ids = [row.id for row in page]
        counted = await connection.execute(
            select(workspace_member.c.workspace_id, func.count().label("members"))
            .where(workspace_member.c.workspace_id.in_(ids))
            .group_by(workspace_member.c.workspace_id)
        )
        counts: dict[uuid.UUID, int] = {row.workspace_id: row.members for row in counted}
        people = select(user.c.id, user.c.display_name.label("name"), literal("user").label("kind"))
        names = people.union_all(select(group.c.id, group.c.name, literal("group"))).subquery()
        administrators = (
            await connection.execute(
                select(workspace_member.c.workspace_id, names.c.id, names.c.kind, names.c.name)
                .join(
                    names,
                    (names.c.id == workspace_member.c.principal_id)
                    & (names.c.kind == workspace_member.c.principal_type),
                )
                .where(
                    workspace_member.c.workspace_id.in_(ids),
                    workspace_member.c.role == "administrator",
                )
                .order_by(names.c.name, names.c.id)
            )
        ).all()
    found: defaultdict[uuid.UUID, list[schemas.WorkspaceAdministrator]] = defaultdict(list)
    for row in administrators:
        found[row.workspace_id].append(
            schemas.WorkspaceAdministrator(
                principal_id=row.id,
                principal_type=row.kind,
                name=row.name,
            )
        )
    return schemas.AdminWorkspaces(
        items=[
            schemas.AdminWorkspace(
                id=row.id,
                name=row.name,
                is_personal=row.is_personal,
                administrators=found[row.id],
                member_count=counts.get(row.id, 0),
            )
            for row in page
        ],
        next_cursor=catalogue.encode_cursor(page[-1].id) if len(rows) > limit else None,
    )
