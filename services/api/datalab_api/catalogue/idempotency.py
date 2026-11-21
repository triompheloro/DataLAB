# SPDX-License-Identifier: AGPL-3.0-or-later
"""`Idempotency-Key` on a creating `POST` (conventions.md, "Concurrency"; #57).

The first request with a key claims it in the request's own transaction; a repeat within 24
hours gets the first answer. A repeat sent while the first still runs waits for it (the claim is
a row under a unique key). The same key with another method, path or body is a conflict. A
request that fails leaves no claim behind, so it can be sent again.
"""

import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Annotated, Any, Final

from datalab_common.errors import ConflictError
from fastapi import Header
from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncConnection

from datalab_api.db.tables import idempotency_key

LIFETIME: Final = timedelta(hours=24)
Key = Annotated[
    str | None,
    Header(alias="Idempotency-Key", min_length=1, max_length=255, pattern=r"^[\x21-\x7e]+$"),
]


@dataclass(frozen=True)
class Replay:
    status: int
    body: Any
    headers: dict[str, str]


def digest(method: str, path: str, body: object) -> str:
    text = json.dumps([method, path, body], sort_keys=True, default=str)
    return hashlib.sha256(text.encode()).hexdigest()


async def claim(
    connection: AsyncConnection, *, user_id: uuid.UUID, key: str, request: str, now: datetime
) -> Replay | None:
    """None when this request is the key's first use; otherwise the first answer."""
    await connection.execute(
        delete(idempotency_key).where(
            idempotency_key.c.user_id == user_id,
            idempotency_key.c.key == key,
            idempotency_key.c.expires_at <= now,
        )
    )
    claimed = (
        await connection.execute(
            insert(idempotency_key)
            .values(user_id=user_id, key=key, request_digest=request, expires_at=now + LIFETIME)
            .on_conflict_do_nothing()
            .returning(idempotency_key.c.key)
        )
    ).first()
    if claimed is not None:
        return None
    first = (
        await connection.execute(
            select(idempotency_key).where(
                idempotency_key.c.user_id == user_id, idempotency_key.c.key == key
            )
        )
    ).one()
    if first.request_digest != request or first.status is None:
        raise ConflictError()
    return Replay(first.status, first.body, dict(first.headers or {}))


async def complete(
    connection: AsyncConnection, *, user_id: uuid.UUID, key: str, answer: Replay
) -> None:
    """Keep the first answer with the claim, in the request's transaction."""
    await connection.execute(
        update(idempotency_key)
        .where(idempotency_key.c.user_id == user_id, idempotency_key.c.key == key)
        .values(status=answer.status, body=answer.body, headers=answer.headers)
    )
