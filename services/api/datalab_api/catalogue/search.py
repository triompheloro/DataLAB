# SPDX-License-Identifier: AGPL-3.0-or-later
"""Global search (resources.md, `GET /search`; FR-NAV-003; #63, decision 11).

Objects are found by name, description and tag, each word of `q` matched as a prefix, among
those the caller may view: the listing filter of authz. Results are ranked by `ts_rank`, then by
id; the cursor is opaque and gives no total, so nothing tells of hidden objects. Column names
join the index when datasets exist (WP-M2-17).
"""

import base64
import binascii
import re
import uuid
from typing import Annotated, Final

from datalab_common.errors import MalformedRequestError
from fastapi import APIRouter, Query
from sqlalchemy import cast, func, literal, select
from sqlalchemy.dialects.postgresql import REGCONFIG

from datalab_api.auth import service as auth
from datalab_api.authz import service as authz
from datalab_api.catalogue import paging, schemas
from datalab_api.catalogue.objects import levels
from datalab_api.catalogue.workspaces import Security
from datalab_api.db.tables import object_

router = APIRouter(prefix="/api/v1/search", tags=["search"])
WORD: Final = re.compile(r"\w+")
MAX_WORDS: Final = 10
# Pages beyond this position are not served: a search is refined, not walked to its end.
MAX_OFFSET: Final = 10_000


def _query(text: str) -> str | None:
    """`word:* & word:*`: every word as a prefix; None when `text` holds no word."""
    words = WORD.findall(text.lower())[:MAX_WORDS]
    return " & ".join(f"{word}:*" for word in words) or None


def _offset(cursor: str | None) -> int:
    if cursor is None:
        return 0
    try:
        found = int(base64.urlsafe_b64decode(cursor.encode() + b"=" * (-len(cursor) % 4)).decode())
    except binascii.Error, UnicodeDecodeError, ValueError:
        raise MalformedRequestError() from None
    if not 0 < found <= MAX_OFFSET:
        raise MalformedRequestError()
    return found


def _cursor(offset: int) -> str:
    return base64.urlsafe_b64encode(str(offset).encode()).decode().rstrip("=")


@router.get("", openapi_extra=authz.requires("signed in", scope="read"))
async def search(
    context: auth.Context,
    who: Security,
    q: Annotated[str, Query(min_length=1, max_length=200)],
    workspace_id: uuid.UUID | None = None,
    limit: paging.Limit = paging.DEFAULT_LIMIT,
    cursor: Annotated[str | None, Query(max_length=32)] = None,
) -> schemas.CatalogueObjects:
    """The objects the caller may view that match every word of `q`, best first (FR-NAV-003)."""
    offset = _offset(cursor)
    words = _query(q)
    if words is None:
        return schemas.CatalogueObjects(items=[])
    query_vector = func.to_tsquery(cast(literal("simple"), REGCONFIG), literal(words))
    rank = func.ts_rank(object_.c.search, query_vector)
    query = select(object_).where(
        object_.c.search.op("@@")(query_vector), authz.visible(who, "view")
    )
    if workspace_id is not None:
        query = query.where(object_.c.workspace_id == workspace_id)
    query = query.order_by(rank.desc(), object_.c.id).offset(offset).limit(limit + 1)
    async with context.database.transaction() as connection:
        await authz.scope(connection, who)
        rows = (await connection.execute(query)).all()
        page = rows[:limit]
        items = await levels(connection, who, page)
    following = offset + limit
    more = len(rows) > limit and following <= MAX_OFFSET
    return schemas.CatalogueObjects(items=items, next_cursor=_cursor(following) if more else None)
