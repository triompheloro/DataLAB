# SPDX-License-Identifier: AGPL-3.0-or-later
"""PostgreSQL `LISTEN` for the services (repository.md, "Module boundaries", backend rule 5).

`listening` holds one connection of the database's pool and calls `callback(payload)` for each
notification of a channel, from the event loop, until the block ends. `follow` keeps doing so
across lost connections. Notifications are sent by `pg_notify` or `NOTIFY` in a transaction and
reach the listener when it commits; a notification sent while nobody listens is lost, so a caller
that must not miss one also rechecks the state from time to time.

The channel is a fixed identifier chosen by the caller, never a user's value.
"""

import asyncio
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any, Final

from datalab_common.database import Database
from datalab_common.logs import get_logger

log = get_logger(__name__)
CHANNEL: Final = re.compile(r"[a-z][a-z0-9_]{0,62}")
# How often a held connection is checked, and how long to wait before connecting again.
WATCH_SECONDS: Final = 1.0
RETRY_SECONDS: Final = 1.0


@asynccontextmanager
async def listening(
    database: Database, channel: str, callback: Callable[[str], None]
) -> AsyncIterator[Any]:
    """Listen to `channel` while the block runs. Yields the driver's connection, whose
    `is_closed()` tells that the connection was lost."""
    if not CHANNEL.fullmatch(channel):
        raise ValueError("a channel is a lower-case identifier")
    async with database.engine.connect() as connection:
        held = await connection.get_raw_connection()
        driver = held.driver_connection
        assert driver is not None  # noqa: S101 - the asyncpg dialect always has one

        def heard(_connection: object, _pid: int, _channel: str, payload: str) -> None:
            callback(payload)

        await driver.add_listener(channel, heard)
        try:
            yield driver
        finally:
            if not driver.is_closed():
                await driver.remove_listener(channel, heard)


async def follow(
    database: Database,
    channel: str,
    callback: Callable[[str], None],
    *,
    connected: Callable[[], Awaitable[None] | None] | None = None,
) -> None:
    """Listen for as long as the task lives, connecting again when the connection is lost.
    `connected` runs after each (re)connection: notifications of the time without one are lost,
    so the caller checks what they would have told."""
    while True:
        try:
            async with listening(database, channel, callback) as driver:
                if connected is not None:
                    outcome = connected()
                    if outcome is not None:
                        await outcome
                while not driver.is_closed():
                    await asyncio.sleep(WATCH_SECONDS)
        except asyncio.CancelledError:
            raise
        except Exception as error:  # the server may restart: listen again
            log.warning("database.listen_failed", "Listening failed", error=error)
        await asyncio.sleep(RETRY_SECONDS)
