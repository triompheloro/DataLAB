# SPDX-License-Identifier: AGPL-3.0-or-later
"""The server event stream of one browser tab (realtime.md, "Server events", "Delivery (#86)").

The tab reads the deployment's stream from its position and keeps the events that are for it:
those of its user, of its session, of everyone, and those of the watchers of an identifier it
watches when its user may view the audience's check target at the time of sending. It sends a
comment every keep-alive interval, checks its session then, and ends after its lifetime.
"""

import asyncio
import json
import secrets
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from dataclasses import dataclass, field

from datalab_common.database import Database
from datalab_common.events import (
    Channel,
    Event,
    UnavailableError,
    Value,
    entry_key,
)

from datalab_api.audit.schemas import Auth
from datalab_api.authz import service as authz

START: str = "0-0"


@dataclass(frozen=True)
class Timing:
    """realtime.md, "Limits": keep-alive every 20 seconds, 30 minutes per stream, Valkey tried
    again every 5 seconds; reads wait at most `block_ms`, under Valkey's socket timeout."""

    keep_alive: float = 20.0
    lifetime: float = 30 * 60.0
    retry: float = 5.0
    block_ms: int = 250


@dataclass(frozen=True)
class Tab:
    user_id: uuid.UUID
    session_id: uuid.UUID
    watched: frozenset[uuid.UUID]
    # The tab's entry among its user's open streams.
    key: str = field(default_factory=lambda: secrets.token_hex(8))


async def admits(database: Database, tab: Tab, event: Event) -> bool:
    """Whether `event` is for `tab`, decided now (realtime.md, "Delivery (#86)")."""
    checks: list[authz.Target] = []
    for audience in event.audiences:
        if (
            audience.everyone
            or tab.user_id in audience.users
            or tab.session_id in audience.sessions
        ):
            return True
        if audience.check is not None and audience.watched & tab.watched:
            checks.append(authz.Target(*audience.check))
    if not checks:
        return False
    async with database.transaction() as connection:
        who = await authz.context_for(connection, user_id=tab.user_id, auth=Auth.session())
        if who is None:
            return False
        for target in checks:
            if (await authz.decide(connection, who, authz.Action("view"), target)).allowed:
                return True
    return False


def _sent(entry_id: str | None, kind: str, data: Mapping[str, Value]) -> str:
    head = "" if entry_id is None or entry_id == START else f"id: {entry_id}\n"
    return f"{head}event: {kind}\ndata: {json.dumps(dict(data))}\n\n"


def _opening(position: str, comment: str = "open") -> str:
    """A comment, with the position as an id-only field (no event is dispatched)."""
    return f": {comment}\n\n" if position == START else f": {comment}\nid: {position}\n\n"


def _resync(channel: Channel, position: str) -> str:
    return _sent(position, "system", {"kind": "resync", "at": channel.clock.now().isoformat()})


async def _start(channel: Channel, last_event_id: str | None) -> tuple[str, bool, bool]:
    """The position to read from, whether Valkey is lost, and whether to resync first."""
    try:
        newest = await channel.newest()
    except UnavailableError:
        return START, True, False
    if last_event_id is None:
        return newest or START, False, False
    if newest is None or entry_key(last_event_id) is None:
        return newest or START, False, True
    # The newest entry: nothing was missed, however old it is. Otherwise the entry must still be
    # in the stream (none after it trimmed, Valkey not restarted) and within the retention.
    if last_event_id == newest:
        return newest, False, False
    try:
        held = await channel.holds(last_event_id)
    except UnavailableError:
        return START, True, False
    if not held or channel.expired(last_event_id):
        return newest, False, True
    return last_event_id, False, False


@dataclass
class _Reader:
    """The tab's position in the stream, and whether Valkey is lost."""

    channel: Channel
    database: Database
    tab: Tab
    timing: Timing
    position: str
    lost: bool

    async def step(self, check_at: float) -> tuple[list[str], bool]:
        """The chunks of one read, and whether the stream ends after them."""
        if self.lost:
            return await self._recover(check_at), False
        try:
            received, self.position = await self.channel.read(
                self.position, block_ms=self.timing.block_ms
            )
        except UnavailableError:
            self.lost = True
            return [], False
        chunks: list[str] = []
        for item in received:
            if await admits(self.database, self.tab, item.event):
                chunks.append(_sent(item.id, item.event.type, item.event.data))
                if item.event.type == "session.ended":
                    return chunks, True
        return chunks, False

    async def _recover(self, check_at: float) -> list[str]:
        try:
            self.position = await self.channel.newest() or START
        except UnavailableError:
            wait = min(self.timing.retry, check_at - time.monotonic())
            await asyncio.sleep(max(0.0, wait))
            return []
        # Events published while Valkey did not answer are lost.
        self.lost = False
        return [_resync(self.channel, self.position)]


async def stream(
    channel: Channel,
    database: Database,
    tab: Tab,
    *,
    last_event_id: str | None,
    timing: Timing,
    ended: Callable[[], Awaitable[str | None]],
) -> AsyncIterator[str]:
    """The chunks of the tab's `text/event-stream` answer."""
    deadline = time.monotonic() + timing.lifetime
    try:
        position, lost, resync = await _start(channel, last_event_id)
        reader = _Reader(channel, database, tab, timing, position, lost)
        yield _opening(position)
        if resync:
            yield _resync(channel, position)
        check_at = time.monotonic() + timing.keep_alive
        while time.monotonic() < deadline:
            chunks, closed = await reader.step(check_at)
            for chunk in chunks:
                yield chunk
            if closed:
                return
            if time.monotonic() >= check_at:
                reason = await ended()
                if reason is not None:
                    yield _sent(None, "session.ended", {"reason": reason})
                    return
                # The position, so that a reconnection resumes from it even when nothing
                # was for this tab: the browser keeps it as the last event id.
                yield _opening(reader.position, "keep-alive")
                await channel.keep_open(tab.user_id, tab.key)
                check_at = time.monotonic() + timing.keep_alive
    finally:
        # Also when the client went away and the response's task is cancelled.
        # The removal runs as a task of its own, which that cancellation does not reach.
        await asyncio.shield(channel.close_stream(tab.user_id, tab.key))
