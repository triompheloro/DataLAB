# SPDX-License-Identifier: AGPL-3.0-or-later
"""Server events (realtime.md, "Server events" and "Delivery (#86)").

A module publishes an event after its transaction commits. Every event goes to one Valkey stream
for the deployment, kept 5 minutes; the API's `events` module reads it for each open tab and
keeps what is for that tab. An event names its audiences: users, sessions, the watchers of some
identifiers with the target their user must be able to view, or everyone. Its data has exactly
the fields realtime.md lists for its type: identifiers and status, never a data value.

Valkey is disposable (data-model.md): publishing never fails the change that publishes, and
while Valkey does not answer the counts of open streams are relaxed.
"""

import asyncio
import json
import re
import uuid
from collections.abc import Awaitable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Final, Literal, Protocol, cast

# datalab: internal-network — the deployment's Valkey (its errors only)
from valkey.exceptions import ValkeyError

from datalab_common import logs
from datalab_common.clock import Clock
from datalab_common.errors import DataLabError

STREAM: Final = "datalab:events:stream"
OPEN: Final = "datalab:events:open:"
RETENTION: Final = timedelta(minutes=5)
# Entries are trimmed a minute after the retention, so that the clocks of the API's replicas and
# of Valkey may differ by that much without an event being lost unseen.
TRIM_AFTER: Final = RETENTION + timedelta(minutes=1)
KEY_TTL_SECONDS: Final = 15 * 60
MAX_OPEN: Final = 5
OPEN_TTL: Final = timedelta(seconds=60)
STORE_TIMEOUT_SECONDS: Final = 0.5
ENTRY_ID: Final = re.compile(r"(\d{1,15})-(\d{1,19})")
log = logs.get_logger(__name__)

# The data fields of each event type (realtime.md, "Server events").
FIELDS: Final[Mapping[str, frozenset[str]]] = {
    "notification": frozenset({"id", "kind", "title", "object_id", "created_at"}),
    "job.updated": frozenset({"id", "type", "status", "progress", "stage"}),
    "run.metric": frozenset({"run_id", "key", "step", "value"}),
    "run.updated": frozenset({"run_id", "status"}),
    "dataset.version": frozenset({"dataset_id", "version"}),
    "document.published": frozenset({"document_id", "version"}),
    "comment.changed": frozenset({"object_id", "thread_id"}),
    "object.changed": frozenset({"object_id", "change"}),
    "permission.changed": frozenset({"object_id"}),
    "session.ended": frozenset({"reason"}),
    "system": frozenset({"kind", "at"}),
}

# What an event's data holds: identifiers, status and times, never a data value. Identifiers and
# times are written as text.
Value = str | int | float | bool | None | uuid.UUID | datetime
CheckKind = Literal["workspace", "folder", "object"]


class TooManyStreamsError(DataLabError):
    """A user's sixth open event stream (realtime.md, "Limits")."""

    code, status = "too_many_streams", 429


class UnavailableError(Exception):
    """Valkey does not answer."""


@dataclass(frozen=True)
class Audience:
    """Who an event is for. Build one with the class methods."""

    users: frozenset[uuid.UUID] = frozenset()
    sessions: frozenset[uuid.UUID] = frozenset()
    watched: frozenset[uuid.UUID] = frozenset()
    check: tuple[CheckKind, uuid.UUID] | None = None
    everyone: bool = False

    def __post_init__(self) -> None:
        kinds = [bool(self.users), bool(self.sessions), bool(self.watched), self.everyone]
        if sum(kinds) != 1 or (self.check is None) == bool(self.watched):
            raise ValueError("an audience is users, sessions, watchers with a check, or everyone")

    @classmethod
    def of_users(cls, *user_ids: uuid.UUID) -> Audience:
        return cls(users=frozenset(user_ids))

    @classmethod
    def of_sessions(cls, *session_ids: uuid.UUID) -> Audience:
        return cls(sessions=frozenset(session_ids))

    @classmethod
    def watchers(
        cls, watched: frozenset[uuid.UUID] | set[uuid.UUID], kind: CheckKind, target: uuid.UUID
    ) -> Audience:
        """The tabs watching one of `watched`, whose user may view `target` when it is sent."""
        return cls(watched=frozenset(watched), check=(kind, target))

    @classmethod
    def of_everyone(cls) -> Audience:
        return cls(everyone=True)


@dataclass(frozen=True)
class Event:
    type: str
    data: Mapping[str, Value]
    audiences: tuple[Audience, ...]

    def __post_init__(self) -> None:
        fields = FIELDS.get(self.type)
        if fields is None or set(self.data) != fields:
            raise ValueError(f"the data of {self.type} has exactly its fields of realtime.md")
        if not self.audiences:
            raise ValueError("an event has at least one audience")


@dataclass(frozen=True)
class Received:
    """An event read from the stream, with its entry identifier."""

    id: str
    event: Event


def _value(value: object) -> Value:
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    return cast("Value", value)


def _ids(values: frozenset[uuid.UUID]) -> list[str]:
    return sorted(map(str, values))


def encode(event: Event) -> dict[str, str]:
    audiences = [
        {
            "users": _ids(item.users),
            "sessions": _ids(item.sessions),
            "watched": _ids(item.watched),
            "check": None if item.check is None else [item.check[0], str(item.check[1])],
            "everyone": item.everyone,
        }
        for item in event.audiences
    ]
    data = {name: _value(value) for name, value in event.data.items()}
    return {"type": event.type, "data": json.dumps(data), "audiences": json.dumps(audiences)}


def _text(value: bytes | str) -> str:
    return value.decode() if isinstance(value, bytes) else value


def decode(fields: Mapping[Any, Any]) -> Event | None:
    """The event of a stream entry; None, and logged, for an entry this version cannot read."""
    try:
        found = {_text(name): _text(value) for name, value in fields.items()}
        audiences = tuple(
            Audience(
                users=frozenset(map(uuid.UUID, item["users"])),
                sessions=frozenset(map(uuid.UUID, item["sessions"])),
                watched=frozenset(map(uuid.UUID, item["watched"])),
                check=(
                    None
                    if item["check"] is None
                    else (item["check"][0], uuid.UUID(item["check"][1]))
                ),
                everyone=bool(item["everyone"]),
            )
            for item in json.loads(found["audiences"])
        )
        return Event(found["type"], json.loads(found["data"]), audiences)
    except KeyError, TypeError, ValueError, UnicodeDecodeError:
        log.warning("events.unreadable", "A stream entry cannot be read")
        return None


def entry_key(entry_id: str) -> tuple[int, int] | None:
    """The order of a stream entry identifier `<milliseconds>-<sequence>`; None when malformed."""
    match = ENTRY_ID.fullmatch(entry_id)
    return None if match is None else (int(match[1]), int(match[2]))


Reply = Awaitable[Any] | Any


class Client(Protocol):
    """The part of `valkey.asyncio.Valkey` the channel uses."""

    def xadd(self, name: str, fields: Mapping[str, str]) -> Reply: ...
    def xtrim(self, name: str, *, minid: str, approximate: bool) -> Reply: ...
    def expire(self, name: str, time: int) -> Reply: ...
    def xrevrange(self, name: str, *, count: int) -> Reply: ...
    def xrange(self, name: str, *, min: str, max: str, count: int) -> Reply: ...
    def xread(self, streams: Mapping[str, str], *, count: int, block: int) -> Reply: ...
    def zadd(self, name: str, mapping: Mapping[str, float]) -> Reply: ...
    def zremrangebyscore(self, name: str, min: float, max: float) -> Reply: ...
    def zcard(self, name: str) -> Reply: ...
    def zrem(self, name: str, *values: str) -> Reply: ...


def channel(app: Any) -> Channel:
    """The application's channel (`app.state.events`), set when the application is built."""
    return cast("Channel", app.state.events)


class Channel:
    """Publishing to and reading from the deployment's event stream. Without a client (no
    Valkey configured), it behaves as when Valkey does not answer."""

    def __init__(self, client: Client | None, clock: Clock) -> None:
        self._client = client
        self._clock = clock

    @property
    def clock(self) -> Clock:
        return self._clock

    async def _call(self, reply: Reply, timeout: float = STORE_TIMEOUT_SECONDS) -> Any:
        try:
            async with asyncio.timeout(timeout):
                return await reply
        except (OSError, ValkeyError) as error:  # TimeoutError is an OSError
            raise UnavailableError(type(error).__name__) from None

    def _store(self) -> Client:
        if self._client is None:
            raise UnavailableError("no Valkey")
        return self._client

    def _now_ms(self) -> int:
        return int(self._clock.now().timestamp() * 1000)

    async def publish(self, event: Event) -> None:
        """Add the event to the stream and trim what is past the retention; never raises."""
        try:
            store = self._store()
            await self._call(store.xadd(STREAM, encode(event)))
            cutoff = self._now_ms() - int(TRIM_AFTER.total_seconds() * 1000)
            await self._call(store.xtrim(STREAM, minid=f"{max(cutoff, 0)}-0", approximate=False))
            await self._call(store.expire(STREAM, KEY_TTL_SECONDS))
        except UnavailableError as error:
            # Only the kind of error: a client's message may name the server's address.
            log.warning(
                "events.publish_failed",
                "An event could not be published",
                event_type=event.type,
                reason=str(error),
            )

    def expired(self, entry_id: str) -> bool:
        """Whether a `Last-Event-ID` is malformed or older than the retention."""
        found = entry_key(entry_id)
        oldest = self._now_ms() - int(RETENTION.total_seconds() * 1000)
        return found is None or found[0] < oldest

    async def newest(self) -> str | None:
        """The identifier of the newest entry; None when Valkey holds no stream."""
        entries = await self._call(self._store().xrevrange(STREAM, count=1))
        return _text(entries[0][0]) if entries else None

    async def holds(self, entry_id: str) -> bool:
        """Whether the stream still holds this entry: nothing after it was trimmed or lost."""
        found = await self._call(self._store().xrange(STREAM, min=entry_id, max=entry_id, count=1))
        return bool(found)

    async def read(self, after: str, *, block_ms: int) -> tuple[list[Received], str]:
        """The entries after `after`, waiting up to `block_ms` for one, and the position after
        them: an entry this version cannot read is passed over, not read again."""
        found = await self._call(
            self._store().xread({STREAM: after}, count=100, block=block_ms),
            STORE_TIMEOUT_SECONDS + block_ms / 1000,
        )
        received: list[Received] = []
        position = after
        for _name, entries in found or []:
            for entry_id, fields in entries:
                position = _text(entry_id)
                event = decode(fields)
                if event is not None:
                    received.append(Received(position, event))
        return received, position

    async def open_stream(self, user_id: uuid.UUID, tab: str) -> bool:
        """Count a newly opened stream of the user; False when it would be one too many."""
        key = f"{OPEN}{user_id}"
        now = self._now_ms()
        try:
            store = self._store()
            await self._call(store.zremrangebyscore(key, 0, now - OPEN_TTL.total_seconds() * 1000))
            await self._call(store.zadd(key, {tab: now}))
            await self._call(store.expire(key, int(OPEN_TTL.total_seconds()) * 2))
            if int(await self._call(store.zcard(key))) > MAX_OPEN:
                await self._call(store.zrem(key, tab))
                return False
        except UnavailableError:
            return True  # relaxed while Valkey does not answer
        return True

    async def keep_open(self, user_id: uuid.UUID, tab: str) -> None:
        key = f"{OPEN}{user_id}"
        try:
            store = self._store()
            await self._call(store.zadd(key, {tab: self._now_ms()}))
            await self._call(store.expire(key, int(OPEN_TTL.total_seconds()) * 2))
        except UnavailableError:
            pass

    async def close_stream(self, user_id: uuid.UUID, tab: str) -> None:
        try:
            await self._call(self._store().zrem(f"{OPEN}{user_id}", tab))
        except UnavailableError:
            pass
