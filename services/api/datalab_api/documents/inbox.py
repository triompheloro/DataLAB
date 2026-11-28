# SPDX-License-Identifier: AGPL-3.0-or-later
"""Moving the sync service's refusals into the audit chain (#158, decision 5; audit.md,
"Writing").

The sync service writes each refused `auth` or `refresh` to `audit_inbox`. The audit writer is the
API service's: it moves each row into the chain as `document.token_refused` within 5 seconds, in the
asynchronous way audit.md allows for denied attempts, and deletes the row. The inbox is written by
another service, so what it holds is never trusted: the entry gets a reason from a fixed
vocabulary and identifiers only.
"""

import asyncio
import uuid
from typing import Any, Final

from datalab_common.clock import Clock
from datalab_common.database import Database
from datalab_common.logs import get_logger
from sqlalchemy import delete, select

from datalab_api.audit import service as audit
from datalab_api.audit.schemas import Actor, Auth, Entry
from datalab_api.db.tables import audit_inbox

log = get_logger(__name__)
BATCH: Final = 100
# Why a connection is refused: the reasons of a signed token (authentication.md), and a document
# or a permission the token does not match.
REASONS: Final = frozenset(
    {"malformed", "key", "signature", "audience", "issuer", "expired", "document", "permission"}
)
INVALID: Final = "invalid"


def _identifier(value: object) -> uuid.UUID | None:
    if not isinstance(value, str):
        return None
    try:
        return uuid.UUID(value)
    except ValueError:
        return None


def entry_of(details: object) -> Entry:
    """The audit entry for a row of the inbox, whatever the row holds."""
    held: dict[str, Any] = details if isinstance(details, dict) else {}
    reason = held.get("reason")
    # Any shape may be there (a list is not hashable): only a string of the vocabulary passes.
    found: dict[str, object] = {
        "reason": reason if isinstance(reason, str) and reason in REASONS else INVALID
    }
    document_id = _identifier(held.get("document_id"))
    user_id = _identifier(held.get("user_id"))
    if document_id is not None:
        found["document_id"] = document_id
    if user_id is not None:
        found["user_id"] = user_id
    return Entry(
        event="document.token_refused",
        actor=Actor.user(user_id) if user_id is not None else Actor.system(),
        auth=Auth.service(),
        outcome="denied",
        object_id=document_id,
        details=found,
    )


def _entry(details: object) -> Entry:
    """`entry_of`, and the entry of an invalid row should it fail: one row never stops the drain."""
    try:
        return entry_of(details)
    except Exception:  # whatever the shape of a row written by another service
        return entry_of(None)


async def drain_inbox(database: Database, clock: Clock) -> int:
    """Move the rows of the inbox into the chain, oldest first; how many were moved."""
    async with database.transaction() as connection:
        # Deleting is claiming: a row is returned to one drain only, and the entries of a drain
        # that fails are not written at all (the delete rolls back with them).
        oldest = select(audit_inbox.c.id).order_by(audit_inbox.c.at, audit_inbox.c.id).limit(BATCH)
        rows = sorted(
            (
                await connection.execute(
                    delete(audit_inbox)
                    .where(audit_inbox.c.id.in_(oldest))
                    .returning(audit_inbox.c.at, audit_inbox.c.id, audit_inbox.c.details)
                )
            ).all(),
            key=lambda row: (row.at, row.id),
        )
        if not rows:
            return 0
        # Last before the commit: the chain's lock is held until then.
        for row in rows:
            await audit.record(connection, _entry(row.details), clock=clock)
    return len(rows)


async def run(database: Database, clock: Clock, interval: float) -> None:
    """Drain the inbox every `interval` seconds for as long as the task lives."""
    while True:
        try:
            while await drain_inbox(database, clock) == BATCH:
                pass
        except Exception as error:  # the next round tries again
            log.error(
                "document.inbox_failed", "Moving refusals to the audit log failed", error=error
            )
        await asyncio.sleep(interval)
