# SPDX-License-Identifier: AGPL-3.0-or-later
"""Telling the sync service that a connected user lost access (#158, decision 4; FR-WS-030).

A trigger notifies `datalab_permissions` in the transaction of any change that can reduce access.
This module then rechecks every `doc_session` row with the authorisation core and notifies
`datalab_sync_revoke` for each that lost its level: the sync service sends `revoked` and closes the
connection with 4403, within 5 seconds of the change's commit. A write session that kept only
`view` lost its level. The recheck also runs on a timer, so that a notification lost while the
listener was away is repaired.
"""

import asyncio
import contextlib
import json
import time
import uuid
from collections.abc import Sequence
from typing import Any, Final

from datalab_common import listen
from datalab_common.database import Database
from datalab_common.logs import get_logger
from sqlalchemy import Row, select, text
from sqlalchemy.ext.asyncio import AsyncConnection

from datalab_api.audit.schemas import Auth
from datalab_api.authz import service as authz
from datalab_api.db.tables import doc_session

log = get_logger(__name__)
PERMISSIONS: Final = "datalab_permissions"
REVOKE: Final = "datalab_sync_revoke"
REASON: Final = "permission_lost"
# A session still open this long after it was told is told again: the sync service may have
# missed the notification.
RENOTIFY_SECONDS: Final = 60.0


async def _lost(connection: AsyncConnection, rows: Sequence[Row[Any]]) -> list[uuid.UUID]:
    """The sessions among `rows` whose user no longer has the level their access needs."""
    contexts: dict[uuid.UUID, authz.SecurityContext | None] = {}
    levels: dict[tuple[uuid.UUID, uuid.UUID], authz.Level | None] = {}
    found: list[uuid.UUID] = []
    for row in rows:
        user_id, document_id = row.user_id, row.document_id
        if user_id not in contexts:
            contexts[user_id] = await authz.context_for(
                connection, user_id=user_id, auth=Auth.session()
            )
        context = contexts[user_id]
        if context is None:
            found.append(row.id)
            continue
        if (user_id, document_id) not in levels:
            levels[(user_id, document_id)] = await authz.level_of(
                connection, context, authz.Target.object(document_id)
            )
        level = levels[(user_id, document_id)]
        if level is None or (row.access == "write" and level == "view"):
            found.append(row.id)
    return found


class Revoker:
    """Rechecks the open sessions and notifies the lost ones."""

    def __init__(self, database: Database) -> None:
        self.database = database
        self._told: dict[uuid.UUID, float] = {}

    async def recheck(self) -> list[uuid.UUID]:
        """Notify `datalab_sync_revoke` for each open session that lost its level and was not told
        in the last minute; the sessions told."""
        async with self.database.transaction() as connection:
            rows = list((await connection.execute(select(doc_session))).all())
            lost = await _lost(connection, rows)
            now = time.monotonic()
            # A session that is gone needs no memory.
            still_lost = set(lost)
            self._told = {key: at for key, at in self._told.items() if key in still_lost}
            told = [
                session_id
                for session_id in lost
                if now - self._told.get(session_id, -RENOTIFY_SECONDS) >= RENOTIFY_SECONDS
            ]
            for session_id in told:
                await connection.execute(
                    text("SELECT pg_notify(:channel, :payload)"),
                    {
                        "channel": REVOKE,
                        "payload": json.dumps({"session": str(session_id), "reason": REASON}),
                    },
                )
                self._told[session_id] = now
        return told

    async def run(self, interval: float) -> None:
        """Recheck at each notification of a permission change and every `interval` seconds."""
        changed = asyncio.Event()

        def heard(_payload: str) -> None:
            changed.set()

        listener = asyncio.create_task(
            listen.follow(self.database, PERMISSIONS, heard, connected=changed.set)
        )
        try:
            while True:
                with contextlib.suppress(TimeoutError):
                    async with asyncio.timeout(interval):
                        await changed.wait()
                changed.clear()
                try:
                    await self.recheck()
                except Exception as error:  # a failed round is repeated at the next change
                    log.error("document.recheck_failed", "Rechecking sessions failed", error=error)
        finally:
            listener.cancel()
