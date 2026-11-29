# SPDX-License-Identifier: AGPL-3.0-or-later
"""The audit log writer and its verification (FR-WS-050 to -052; audit.md).

- `record(connection, entry)` writes an entry in the caller's transaction, so the action and its
  entry commit together or not at all. `record_refused(database, entry)` writes in a
  transaction of its own, for an action that is refused and rolled back.
- Entries are chained: each one's hash is SHA-256 of the previous hash and of a canonical
  serialisation of its own fields, every value in the form PostgreSQL returns it, so that
  verification recomputes the same bytes. Writers take a transaction-level advisory lock, so the
  sequence has no duplicate and no gap even with concurrent writers.
- `checkpoint(connection, key, anchor)` records the last sequence number and hash, authenticated
  with HMAC-SHA-256 and the audit checkpoint key of the secrets volume, after checking the chain
  since the anchor: a copy of the latest checkpoint in a file outside the database, which someone
  with only database access cannot change. `checkpointed(database, ...)` commits the checkpoint,
  then advances the anchor.
- `verify(connection, key, anchor)` recomputes the chain, checks the checkpoints and the anchor,
  and names the first broken sequence number.

Callers must know: the chain's lock is held from `record()` until the transaction ends, so
`record()` comes last before the commit, and `record_refused()` is never called while a
transaction that recorded is still open (it would wait for that lock; `lock_timeout` turns the
wait into an error).
"""

import asyncio
import contextlib
import fcntl
import hashlib
import hmac
import ipaddress
import json
import math
import os
import re
import stat
import tempfile
import uuid
from collections.abc import Awaitable, Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

from datalab_common import correlation
from datalab_common.clock import Clock, SystemClock
from datalab_common.database import Database
from datalab_common.logs import get_logger
from sqlalchemy import insert, select, text
from sqlalchemy.dialects.postgresql import insert as upsert
from sqlalchemy.ext.asyncio import AsyncConnection

from datalab_api.audit.catalogue import EVENTS
from datalab_api.audit.schemas import OUTCOMES, Actor, AuditError, Auth, Entry
from datalab_api.db.tables import audit_checkpoint, audit_event

GENESIS: Final = bytes(32)
# An arbitrary constant naming the audit chain's lock among the server's advisory locks.
CHAIN_LOCK: Final = 0x41_75_64_69_74  # "Audit"
IDENTIFIER = re.compile(r"[a-z0-9][a-z0-9_.:-]{0,63}")
UUID_TEXT = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
LONG_HEX = re.compile(r"[0-9a-f]{24,}")
# A long run without separators looks random: a token or key in some encoding, not a name.
LONG_RUN = re.compile(r"[a-z0-9]{33,}")
SECRET_PREFIXES: Final = ("dlp_",)
MAX_NUMBER: Final = 2**53
MAX_LIST: Final = 50
KEY_BYTES: Final = 32
ANCHOR_FILE: Final = "checkpoint.json"
LOCK_FILE: Final = ".checkpoint.lock"
CANONICAL_FIELDS: Final = (
    "seq",
    "time",
    "actor_id",
    "actor_type",
    "on_behalf_of",
    "auth",
    "auth_token_id",
    "source_addr",
    "event",
    "workspace_id",
    "object_type",
    "object_id",
    "outcome",
    "details",
    "correlation_id",
)
UUID_FIELDS: Final = ("workspace_id", "object_id", "on_behalf_of")
REFUSED: Final = (
    "audit details are identifiers, counts, durations or names from a fixed vocabulary (FR-WS-051)"
)

log = get_logger(__name__)


# --- Checking what is written ------------------------------------------------------------


def _detail_value(value: object) -> object:
    """The value as PostgreSQL's jsonb returns it, or AuditError when it could be a secret or a
    data value."""
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and abs(value) < MAX_NUMBER:
        return value
    if isinstance(value, float) and math.isfinite(value) and abs(value) < MAX_NUMBER:
        return 0.0 if value == 0 else value  # jsonb has no negative zero
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, str) and (UUID_TEXT.fullmatch(value) or _name(value)):
        return value
    if isinstance(value, list | tuple) and len(value) <= MAX_LIST:
        if any(isinstance(item, list | tuple) for item in value):
            raise AuditError(REFUSED)
        return [_detail_value(item) for item in value]
    raise AuditError(REFUSED)


def is_detail_value(value: object) -> bool:
    """Whether `value` may be written as an audit detail."""
    try:
        _detail_value(value)
    except AuditError:
        return False
    return True


def _name(value: str) -> bool:
    return (
        bool(IDENTIFIER.fullmatch(value))
        and not LONG_HEX.search(value)
        and not LONG_RUN.search(value)
        and not value.startswith(SECRET_PREFIXES)
    )


def _uuid(name: str, value: object) -> uuid.UUID | None:
    if value is None or isinstance(value, uuid.UUID):
        return value
    raise AuditError(f"{name} is a UUID")


def _address(value: str | None) -> str | None:
    """The address as PostgreSQL returns an `inet`: compressed, lower case."""
    if value is None:
        return None
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        raise AuditError("a source address is an IP address") from None
    if isinstance(address, ipaddress.IPv6Address) and address.scope_id is not None:
        raise AuditError("a source address has no zone")  # inet would drop it
    return str(address)


def _check(entry: Entry) -> dict[str, object]:
    allowed = EVENTS.get(entry.event)
    if allowed is None:
        raise AuditError(f"event {entry.event!r} is not in the catalogue")
    if entry.outcome not in OUTCOMES:
        raise AuditError(f"outcome {entry.outcome!r} is not one of {', '.join(OUTCOMES)}")
    unknown = set(entry.details) - allowed
    if unknown:
        raise AuditError(f"details {sorted(unknown)} are not allowed for {entry.event}")
    if entry.object_type is not None and not IDENTIFIER.fullmatch(entry.object_type):
        raise AuditError("an object type is an identifier")
    if (entry.auth.method == "api_token") != (entry.auth.token_id is not None):
        raise AuditError("a token id is given exactly when the method is api_token")
    if (entry.actor.type == "user") != (entry.actor.id is not None):
        raise AuditError("an actor id is given exactly for a user")
    return {name: _detail_value(value) for name, value in sorted(entry.details.items())}


# --- The chain ---------------------------------------------------------------------------


def _text(value: object) -> object:
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")
    if isinstance(value, uuid.UUID | ipaddress.IPv4Address | ipaddress.IPv6Address):
        return str(value)
    return value


def canonical(row: dict[str, Any]) -> bytes:
    """The bytes an entry's hash covers: its fields in a fixed order, as compact JSON."""
    fields = [[name, _text(row[name])] for name in CANONICAL_FIELDS]
    return json.dumps(fields, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def chain_hash(previous: bytes, row: dict[str, Any]) -> bytes:
    return hashlib.sha256(previous + canonical(row)).digest()


async def _last(connection: AsyncConnection) -> tuple[int, bytes]:
    found = (
        await connection.execute(
            select(audit_event.c.seq, audit_event.c.hash)
            .order_by(audit_event.c.seq.desc())
            .limit(1)
        )
    ).first()
    return (found[0], bytes(found[1])) if found is not None else (0, GENESIS)


async def hold_chain(connection: AsyncConnection) -> None:
    """Take the chain's lock for the session of `connection`, which must not be in a transaction.
    A transaction that records an entry and needs a snapshot of its own (REPEATABLE READ) takes
    it first, so that its snapshot is taken after the wait and no other writer's entry makes its
    head stale. The transaction's own lock then finds it already held. `release_chain` follows."""
    await connection.execute(text("SET lock_timeout = '10s'"))
    try:
        await connection.execute(text("SELECT pg_advisory_lock(:key)"), {"key": CHAIN_LOCK})
    finally:
        await connection.execute(text("RESET lock_timeout"))


async def release_chain(connection: AsyncConnection) -> None:
    await connection.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": CHAIN_LOCK})


async def _lock(connection: AsyncConnection) -> None:
    await connection.execute(text("SET LOCAL lock_timeout = '10s'"))
    await connection.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": CHAIN_LOCK})


def _now(clock: Clock | None) -> datetime:
    time = (clock or SystemClock()).now()
    if time.tzinfo is None:
        raise AuditError("the audit clock gives aware times")
    return time.astimezone(UTC)


async def record(connection: AsyncConnection, entry: Entry, *, clock: Clock | None = None) -> int:
    """Write `entry` in the caller's transaction and return its sequence number. Call it last
    before the commit: the chain's lock is held until then."""
    details = _check(entry)
    row: dict[str, Any] = {
        "time": _now(clock),
        "actor_id": _uuid("actor_id", entry.actor.id),
        "actor_type": entry.actor.type,
        "on_behalf_of": _uuid("on_behalf_of", entry.on_behalf_of),
        "auth": entry.auth.method,
        "auth_token_id": _uuid("auth_token_id", entry.auth.token_id),
        "source_addr": _address(entry.source_addr),
        "event": entry.event,
        "workspace_id": _uuid("workspace_id", entry.workspace_id),
        "object_type": entry.object_type,
        "object_id": _uuid("object_id", entry.object_id),
        "outcome": entry.outcome,
        "details": details,
        "correlation_id": correlation.current(),
    }
    await _lock(connection)
    seq, previous = await _last(connection)
    row["seq"] = seq + 1
    await connection.execute(
        insert(audit_event).values(**row, prev_hash=previous, hash=chain_hash(previous, row))
    )
    return seq + 1


async def record_refused(database: Database, entry: Entry) -> int:
    """Write the entry of a refused action in a transaction of its own (audit.md, "Writing").
    Never call it while a transaction that recorded is open."""
    async with database.transaction() as connection:
        return await record(connection, entry)


# --- Checkpoints -------------------------------------------------------------------------


@dataclass(frozen=True, repr=False)
class CheckpointKey:
    """The audit checkpoint key: 256 bits in a file of the secrets volume."""

    material: bytes

    def __repr__(self) -> str:
        return f"CheckpointKey(id={self.id!r})"

    @property
    def id(self) -> str:
        """A short identifier of the key, recorded with each checkpoint; not the key."""
        return hashlib.sha256(b"datalab audit key id\x00" + self.material).hexdigest()[:16]

    def mac(self, seq: int, hash_value: bytes, time: datetime) -> bytes:
        message = json.dumps(
            [self.id, seq, hash_value.hex(), _text(time)], separators=(",", ":")
        ).encode()
        return hmac.new(self.material, message, hashlib.sha256).digest()

    @classmethod
    def load(cls, path: Path) -> CheckpointKey:
        try:
            status = path.stat()
            material = path.read_bytes()
        except OSError:
            raise AuditError(f"the audit checkpoint key {path.name} cannot be read") from None
        if not stat.S_ISREG(status.st_mode) or status.st_mode & (stat.S_IRWXG | stat.S_IRWXO):
            raise AuditError(f"the audit checkpoint key {path.name} is readable by others")
        if len(material) != KEY_BYTES:
            raise AuditError(f"the audit checkpoint key {path.name} is not a 256-bit key")
        return cls(material)


@dataclass(frozen=True)
class Mark:
    seq: int
    hash: bytes
    time: datetime
    key_id: str
    mac: bytes


class Anchor:
    """The latest checkpoint, kept outside the database (audit.md, "Tamper evidence"): removing
    the newest entries together with their checkpoints is still detected against it."""

    def __init__(self, folder: Path) -> None:
        self.path = folder / ANCHOR_FILE

    def write(self, mark: Mark) -> None:
        """Replace the anchor with `mark`, atomically, under the anchor's lock."""
        with self._locked():
            self._replace(mark)

    def advance(self, mark: Mark) -> None:
        """Write `mark` unless the anchor already names a later checkpoint. Writers in other
        processes (the API's replicas, the operator's commands) are serialised by a lock file."""
        with self._locked():
            newest = self._read()
            if newest is None or newest.seq <= mark.seq:
                self._replace(mark)

    @contextlib.contextmanager
    def _locked(self) -> Iterator[None]:
        descriptor = os.open(self.path.with_name(LOCK_FILE), os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            yield
        finally:
            os.close(descriptor)  # closing releases the lock

    def _replace(self, mark: Mark) -> None:
        content = json.dumps(
            {
                "seq": mark.seq,
                "hash": mark.hash.hex(),
                "time": _text(mark.time),
                "key_id": mark.key_id,
                "mac": mark.mac.hex(),
            }
        ).encode()
        descriptor, temporary = tempfile.mkstemp(dir=self.path.parent, prefix=f".{ANCHOR_FILE}.")
        try:
            with os.fdopen(descriptor, "wb") as file:
                file.write(content)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary, self.path)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise
        folder = os.open(self.path.parent, os.O_RDONLY)
        try:
            os.fsync(folder)  # the rename itself survives a crash
        finally:
            os.close(folder)

    def read(self) -> Mark | None:
        with self._locked():
            return self._read()

    def _read(self) -> Mark | None:
        try:
            content = json.loads(self.path.read_bytes())
            return Mark(
                int(content["seq"]),
                bytes.fromhex(content["hash"]),
                datetime.fromisoformat(content["time"]),
                str(content["key_id"]),
                bytes.fromhex(content["mac"]),
            )
        except FileNotFoundError:
            return None
        except OSError, ValueError, KeyError, TypeError:
            raise AuditError("the audit anchor cannot be read") from None


class ChainBrokenError(AuditError):
    """The chain does not hold since the anchor: a checkpoint would vouch for a changed log."""

    def __init__(self, seq: int, reason: str) -> None:
        super().__init__(reason)
        self.seq = seq


async def _broken_since(connection: AsyncConnection, start: Mark | None) -> int | None:
    """The first entry after `start` (the anchor) that breaks the chain, or None."""
    seq, previous = (start.seq, start.hash) if start else (0, GENESIS)
    if start is not None:
        found = (
            await connection.execute(
                select(audit_event.c.hash).where(audit_event.c.seq == start.seq)
            )
        ).first()
        if found is None or bytes(found[0]) != start.hash:
            return start.seq
    result = await connection.stream(
        select(audit_event).where(audit_event.c.seq > seq).order_by(audit_event.c.seq)
    )
    async for found in result:
        row = dict(found._mapping)
        if row["seq"] != seq + 1:
            return seq + 1
        if bytes(row["prev_hash"]) != previous or bytes(row["hash"]) != chain_hash(previous, row):
            return int(row["seq"])
        seq, previous = row["seq"], bytes(row["hash"])
    return None


async def _check_since_anchor(
    connection: AsyncConnection, key: CheckpointKey, newest: Mark | None
) -> None:
    if newest is None:
        marked = (await connection.execute(select(audit_checkpoint.c.seq).limit(1))).first()
        if marked is not None:
            raise ChainBrokenError(marked[0], "the checkpoint copy outside the database is missing")
    elif not _authentic(newest, {key.id: key}):
        raise ChainBrokenError(newest.seq, f"the checkpoint at {newest.seq} is not authentic")
    broken = await _broken_since(connection, newest)
    if broken is not None:
        raise ChainBrokenError(broken, f"the chain is broken at entry {broken}")


async def checkpoint(
    connection: AsyncConnection, key: CheckpointKey, anchor: Anchor, *, clock: Clock | None = None
) -> Mark | None:
    """Record a checkpoint of the last entry in the caller's transaction and return it (None: no
    entry). It first checks the chain from the anchor to the last entry, and raises ChainBrokenError
    rather than vouch for a log changed since. The caller writes the returned mark to the anchor
    once the transaction has committed (`Anchor.advance`), never before."""
    await _lock(connection)
    await _check_since_anchor(connection, key, anchor.read())
    return await _mark(connection, key, clock)


async def _mark(
    connection: AsyncConnection, key: CheckpointKey, clock: Clock | None
) -> Mark | None:
    seq, hash_value = await _last(connection)
    if seq == 0:
        return None
    return await _mark_entry(connection, key, seq, hash_value, clock)


async def _mark_entry(
    connection: AsyncConnection,
    key: CheckpointKey,
    seq: int,
    hash_value: bytes,
    clock: Clock | None,
) -> Mark:
    time = _now(clock)
    mark = Mark(seq, hash_value, time, key.id, key.mac(seq, hash_value, time))
    await connection.execute(
        upsert(audit_checkpoint)
        .values(seq=seq, hash=hash_value, time=time, key_id=key.id, mac=mark.mac)
        .on_conflict_do_nothing(index_elements=["seq"])
    )
    return mark


async def checkpointed(database: Database, key: CheckpointKey, anchor: Anchor, actor: Actor) -> int:
    """Record a checkpoint in a transaction of its own, then advance the anchor once it has
    committed; return the checkpoint's sequence number (0: no entry). When the chain is broken
    since the anchor, record `audit.verified` with outcome `error` and raise ChainBrokenError."""
    try:
        async with database.transaction() as connection:
            mark = await checkpoint(connection, key, anchor)
    except ChainBrokenError:
        async with database.transaction() as connection:
            await verify_and_record(connection, key, anchor, actor, Auth.service())
        raise
    if mark is None:
        return 0
    anchor.advance(mark)
    return mark.seq


async def reanchor(
    database: Database, key: CheckpointKey, anchor: Anchor, actor: Actor
) -> Verification:
    """After the operator has investigated a refused checkpoint: verify, record
    `audit.reanchored` with what the verification found, and checkpoint the current head without
    the check since the anchor, then rewrite the anchor (audit.md, "Tamper evidence"). The record
    of the break is that entry, covered from then on by the chain and the new anchor."""
    async with database.transaction() as connection:
        await _lock(connection)
        result = await verify(connection, key, anchor)
        details: dict[str, object] = {
            "entry_count": result.checked,
            "checkpoint_count": result.checkpoints,
        }
        if result.first_broken_seq is not None:
            details["first_broken_seq"] = result.first_broken_seq
        seq = await record(
            connection,
            Entry(
                event="audit.reanchored",
                actor=actor,
                auth=Auth.service(),
                outcome="success",
                details=details,
            ),
        )
        _, hash_value = await _last(connection)
        mark = await _mark_entry(connection, key, seq, hash_value, None)
    anchor.write(mark)
    return result


# --- Verification ------------------------------------------------------------------------


@dataclass(frozen=True)
class Verification:
    intact: bool
    checked: int
    checkpoints: int
    first_broken_seq: int | None = None
    reason: str = ""


def _authentic(mark: Mark, keys: dict[str, CheckpointKey]) -> bool:
    key = keys.get(mark.key_id)
    return key is not None and hmac.compare_digest(
        mark.mac, key.mac(mark.seq, mark.hash, mark.time)
    )


def _expected_hashes(
    marks: list[Mark], outside: Mark | None, keys: dict[str, CheckpointKey]
) -> tuple[dict[int, bytes], Verification | None]:
    """The hash each checkpoint (and the anchor) fixes for its entry, or why they cannot be
    trusted."""
    count = len(marks)
    for mark in [*marks, *([outside] if outside else [])]:
        if not _authentic(mark, keys):
            broken = f"the checkpoint at {mark.seq} is not authentic"
            return {}, Verification(False, 0, count, mark.seq, broken)
    if outside is None and marks:
        broken = "the checkpoint copy outside the database is missing"
        return {}, Verification(False, 0, count, marks[-1].seq + 1, broken)
    wanted = {mark.seq: mark.hash for mark in marks}
    if outside is not None and wanted.setdefault(outside.seq, outside.hash) != outside.hash:
        broken = f"the checkpoint at {outside.seq} differs from its copy"
        return {}, Verification(False, 0, count, outside.seq, broken)
    return wanted, None


async def verify(connection: AsyncConnection, key: CheckpointKey, anchor: Anchor) -> Verification:
    """Recompute the chain from the first entry and check every checkpoint, and the anchor,
    against it. Checkpoints are read first: entries written meanwhile only extend the chain."""
    rows = (
        await connection.execute(select(audit_checkpoint).order_by(audit_checkpoint.c.seq))
    ).all()
    marks = [Mark(r.seq, bytes(r.hash), r.time, r.key_id, bytes(r.mac)) for r in rows]
    count = len(marks)
    try:
        outside = anchor.read()
    except AuditError as error:
        return Verification(False, 0, count, None, str(error))
    wanted, refused = _expected_hashes(marks, outside, {key.id: key})
    if refused is not None:
        return refused
    previous, expected = GENESIS, 1
    result = await connection.stream(select(audit_event).order_by(audit_event.c.seq))
    async for found in result:
        row = dict(found._mapping)
        seq = row["seq"]
        if seq != expected:
            broken = f"entry {expected} is missing or out of order"
            return Verification(False, expected - 1, count, min(seq, expected), broken)
        if bytes(row["prev_hash"]) != previous or bytes(row["hash"]) != chain_hash(previous, row):
            return Verification(False, seq - 1, count, seq, f"entry {seq} does not match the chain")
        previous = bytes(row["hash"])
        if wanted.get(seq, previous) != previous:
            return Verification(
                False, seq - 1, count, seq, f"entry {seq} differs from its checkpoint"
            )
        expected = seq + 1
    checked, newest = expected - 1, max(wanted, default=0)
    if newest > checked:
        broken = f"entries after {checked} are missing (checkpoint at {newest})"
        return Verification(False, checked, count, checked + 1, broken)
    return Verification(True, checked, count)


async def verify_and_record(
    connection: AsyncConnection, key: CheckpointKey, anchor: Anchor, actor: Actor, auth: Auth
) -> Verification:
    """Verify, then record the result as `audit.verified` (audit.md, "Tamper evidence")."""
    result = await verify(connection, key, anchor)
    details: dict[str, object] = {
        "entry_count": result.checked,
        "checkpoint_count": result.checkpoints,
    }
    if result.first_broken_seq is not None:
        details["first_broken_seq"] = result.first_broken_seq
    await record(
        connection,
        Entry(
            event="audit.verified",
            actor=actor,
            auth=auth,
            outcome="success" if result.intact else "error",
            details=details,
        ),
    )
    return result


DAY: Final = 24 * 3600.0


async def daily_checkpoints(
    database: Database,
    key: CheckpointKey,
    anchor: Anchor,
    *,
    interval: float = DAY,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    """Record a checkpoint now and then every `interval` seconds, for as long as the service
    runs (audit.md, "Tamper evidence": every day). A failed checkpoint is logged and retried at
    the next interval; the task ends only when it is cancelled."""
    while True:
        try:
            seq = await checkpointed(database, key, anchor, Actor.system())
            log.info("audit.checkpointed", "Audit checkpoint recorded", seq=seq)
        except ChainBrokenError as error:
            log.error(
                "audit.checkpoint_refused",
                "Audit checkpoint refused: the log changed since the last one",
                first_broken_seq=error.seq,
            )
        except Exception as error:  # the next interval tries again
            log.error("audit.checkpoint_failed", "Audit checkpoint not recorded", error=error)
        await sleep(interval)


async def stop(task: asyncio.Task[None]) -> None:
    """Cancel a background task and wait until it has ended."""
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        current = asyncio.current_task()
        if current is not None and current.cancelling():
            raise  # the caller itself is being cancelled
