# SPDX-License-Identifier: AGPL-3.0-or-later
"""The documents module's surface for the rest of the API service (repository.md, "Module
boundaries"): its router, and what runs beside the requests while the service lives."""

import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from datalab_common.clock import Clock
from datalab_common.database import Database
from datalab_common.logs import get_logger

from datalab_api.auth import service as auth
from datalab_api.documents.inbox import drain_inbox
from datalab_api.documents.inbox import run as drain_periodically
from datalab_api.documents.revocation import Revoker
from datalab_api.documents.commands import router as commands_router
from datalab_api.documents.routes import router
from datalab_api.documents.signing import Signing, publish_keys
from datalab_api.documents.versions import router as versions_router

__all__ = [
    "Revoker",
    "Signing",
    "commands_router",
    "drain_inbox",
    "publish_keys",
    "router",
    "serving",
    "versions_router",
]

log = get_logger(__name__)
# Both are within the 5 seconds the specification gives (audit.md, "Writing"; realtime.md).
INBOX_SECONDS = 1.0


async def _keep_keys(database: Database, signing: Signing, interval: float) -> None:
    """Publish the accepted keys again after a rotation: the secrets volume is read once an
    `interval`."""
    while True:
        await asyncio.sleep(interval)
        try:
            if await signing.reload() and signing.keys is not None:
                await publish_keys(database, signing.keys)
                log.info("document.keys_published", "The accepted token keys changed")
        except (auth.signed.SigningKeyError, OSError) as error:
            # The keys in use stay; a key file that cannot be read is for the operator.
            log.error(
                "document.keys_unreadable", "The token signing keys cannot be read", error=error
            )
        except Exception as error:  # the database may be away: the next round tries again
            log.error("document.keys_failed", "Publishing the token keys failed", error=error)


@asynccontextmanager
async def serving(
    database: Database, clock: Clock, *, signing: Signing | None, interval: float = 60.0
) -> AsyncIterator[None]:
    """Run what the module does beside requests (#158): publish the token keys, recheck the open
    sessions of the sync service at each permission change and every `interval` seconds, and move
    its refusals into the audit chain. Without a usable signing key the service does not start
    (`SigningKeyError`)."""
    tasks: list[asyncio.Task[None]] = []
    if signing is not None and await signing.load() and signing.keys is not None:
        await publish_keys(database, signing.keys)
        if signing.path is not None:
            tasks.append(asyncio.create_task(_keep_keys(database, signing, interval)))
    tasks.append(asyncio.create_task(Revoker(database).run(interval)))
    tasks.append(asyncio.create_task(drain_periodically(database, clock, INBOX_SECONDS)))
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        for task in tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task
