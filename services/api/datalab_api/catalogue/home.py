# SPDX-License-Identifier: AGPL-3.0-or-later
"""The home page's content: recent objects and favourites (resources.md, `/me/recent` and
`/me/favourites`; FR-NAV-001; #63, decision 12).

Both are the caller's own rows. Listings show only the objects still visible to the caller and
not deleted, through the listing filter of authz; an object can be marked a favourite only if the
caller may view it. Marking a favourite is a personal preference with no audit event (the row of
resources.md says "—").
"""

import uuid

from fastapi import APIRouter, Response
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert

from datalab_api.auth import service as auth
from datalab_api.authz import service as authz
from datalab_api.catalogue import paging, schemas
from datalab_api.catalogue.objects import levels
from datalab_api.catalogue.workspaces import Security, UnknownError
from datalab_api.db.tables import favourite, object_, object_visit

router = APIRouter(prefix="/api/v1/me", tags=["me"])
RECENT = 50


@router.get("/recent", openapi_extra=authz.requires("signed in", scope="read"))
async def recent(context: auth.Context, who: Security) -> schemas.CatalogueObjects:
    """The last objects the caller opened, most recent first: at most 50."""
    query = (
        select(object_)
        .join(object_visit, object_visit.c.object_id == object_.c.id)
        .where(object_visit.c.user_id == who.user_id, authz.visible(who, "view"))
        .order_by(object_visit.c.visited_at.desc(), object_.c.id)
        .limit(RECENT)
    )
    async with context.database.transaction() as connection:
        await authz.scope(connection, who)
        rows = (await connection.execute(query)).all()
        items = await levels(connection, who, rows)
    return schemas.CatalogueObjects(items=items)


@router.get("/favourites", openapi_extra=authz.requires("signed in", scope="read"))
async def favourites(
    context: auth.Context,
    who: Security,
    limit: paging.Limit = paging.DEFAULT_LIMIT,
    cursor: paging.Cursor = None,
) -> schemas.CatalogueObjects:
    """The caller's favourites that they may still view."""
    after = paging.decode_cursor(cursor)
    query = (
        select(object_)
        .join(favourite, favourite.c.object_id == object_.c.id)
        .where(favourite.c.user_id == who.user_id, authz.visible(who, "view"))
        .order_by(object_.c.id)
    )
    if after is not None:
        query = query.where(object_.c.id > after)
    async with context.database.transaction() as connection:
        await authz.scope(connection, who)
        rows = (await connection.execute(query.limit(limit + 1))).all()
        page = rows[:limit]
        items = await levels(connection, who, page)
    return schemas.CatalogueObjects(
        items=items,
        next_cursor=paging.encode_cursor(page[-1].id) if len(rows) > limit else None,
    )


@router.put(
    "/favourites/{object_id}",
    status_code=204,
    response_class=Response,
    openapi_extra=authz.requires("signed in", scope="write"),
)
async def add_favourite(context: auth.Context, who: Security, object_id: uuid.UUID) -> Response:
    """Mark an object the caller may view as a favourite; marking it again changes nothing."""
    async with context.database.transaction() as connection:
        await authz.scope(connection, who)
        seen = (
            await connection.execute(
                select(object_.c.id).where(object_.c.id == object_id, authz.visible(who, "view"))
            )
        ).first()
        if seen is None:
            raise UnknownError()
        await connection.execute(
            insert(favourite)
            .values(user_id=who.user_id, object_id=object_id, created_at=context.clock.now())
            .on_conflict_do_nothing(index_elements=["user_id", "object_id"])
        )
    return Response(status_code=204)


@router.delete(
    "/favourites/{object_id}",
    status_code=204,
    response_class=Response,
    openapi_extra=authz.requires("signed in", scope="write"),
)
async def remove_favourite(context: auth.Context, who: Security, object_id: uuid.UUID) -> Response:
    """Remove a favourite of the caller's; removing one that is not there changes nothing."""
    async with context.database.transaction() as connection:
        await authz.scope(connection, who)
        await connection.execute(
            delete(favourite).where(
                favourite.c.user_id == who.user_id, favourite.c.object_id == object_id
            )
        )
    return Response(status_code=204)
