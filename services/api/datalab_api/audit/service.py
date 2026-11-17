# SPDX-License-Identifier: AGPL-3.0-or-later
"""The audit log writer and its verification (FR-WS-050 to -052; audit.md).

- `record(connection, entry)` writes an entry in the caller's transaction, so the action and its
  entry commit together or not at all. `record_refused(database, entry)` writes in a
  transaction of its own, for an action that is refused and rolled back.
- Entries are chained: each one's hash is SHA-256 of the previous hash and of a canonical
  serialisation of its own fields. Writers take a transaction-level advisory lock, so the
  sequence has no duplicate and no gap even with concurrent writers.
- `checkpoint(connection, key)` records the last sequence number and hash, authenticated with
  HMAC-SHA-256 and the audit checkpoint key of the secrets volume, outside the database.
- `verify(connection, key)` recomputes the chain and checks the checkpoints, and names the first
  broken sequence number.
"""

import asyncio
import hashlib
import hmac
import ipaddress
import json
import math
import re
import stat
import uuid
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
MAX_NUMBER: Final = 2**53
MAX_LIST: Final = 50
KEY_BYTES: Final = 32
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
REFUSED: Final = (
    "audit details are identifiers, counts, durations or names from a fixed vocabulary (FR-WS-051)"
)


# --- Checking what is written ------------------------------------------------------------


def _detail_value(value: object) -> object:
    """The value as stored, or AuditError when it could be a secret or a data value."""
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and abs(value) < MAX_NUMBER:
        return value
    if isinstance(value, float) and math.isfinite(value) and abs(value) < MAX_NUMBER:
        return value
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, str) and (
        UUID_TEXT.fullmatch(value) or (IDENTIFIER.fullmatch(value) and not LONG_HEX.search(value))
    ):
        return value
    if isinstance(value, list | tuple) and len(value) <= MAX_LIST:
        if any(isinstance(item, list | tuple) for item in value):
            raise AuditError(REFUSED)
        return [_detail_value(item) for item in value]
    raise AuditError(REFUSED)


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
    if entry.source_addr is not None:
        try:
            ipaddress.ip_address(entry.source_addr)
        except ValueError:
            raise AuditError("a source address is an IP address") from None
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


async def _lock(connection: AsyncConnection) -> None:
    await connection.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": CHAIN_LOCK})


async def record(connection: AsyncConnection, entry: Entry, *, clock: Clock | None = None) -> int:
    """Write `entry` in the caller's transaction and return its sequence number."""
    details = _check(entry)
    await _lock(connection)
    seq, previous = await _last(connection)
    row: dict[str, Any] = {
        "seq": seq + 1,
        "time": (clock or SystemClock()).now(),
        "actor_id": entry.actor.id,
        "actor_type": entry.actor.type,
        "on_behalf_of": entry.on_behalf_of,
        "auth": entry.auth.method,
        "auth_token_id": entry.auth.token_id,
        "source_addr": entry.source_addr,
        "event": entry.event,
        "workspace_id": entry.workspace_id,
        "object_type": entry.object_type,
        "object_id": entry.object_id,
        "outcome": entry.outcome,
        "details": details,
        "correlation_id": correlation.current(),
    }
    await connection.execute(
        insert(audit_event).values(**row, prev_hash=previous, hash=chain_hash(previous, row))
    )
    return seq + 1


async def record_refused(database: Database, entry: Entry) -> int:
    """Write the entry of a refused action in a transaction of its own (audit.md, "Writing")."""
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
        message = json.dumps([seq, hash_value.hex(), _text(time)], separators=(",", ":")).encode()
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


async def checkpoint(
    connection: AsyncConnection, key: CheckpointKey, *, clock: Clock | None = None
) -> int:
    """Record the last entry's sequence number and hash; return that number (0: no entry)."""
    await _lock(connection)
    seq, hash_value = await _last(connection)
    if seq == 0:
        return 0
    time = (clock or SystemClock()).now()
    await connection.execute(
        upsert(audit_checkpoint)
        .values(
            seq=seq, hash=hash_value, time=time, key_id=key.id, mac=key.mac(seq, hash_value, time)
        )
        .on_conflict_do_nothing(index_elements=["seq"])
    )
    return seq


# --- Verification ------------------------------------------------------------------------


@dataclass(frozen=True)
class Verification:
    intact: bool
    checked: int
    checkpoints: int
    first_broken_seq: int | None = None
    reason: str = ""


async def verify(connection: AsyncConnection, key: CheckpointKey) -> Verification:
    """Recompute the chain from the first entry and check every checkpoint against it."""
    previous, expected, checked = GENESIS, 1, 0
    hashes: dict[int, bytes] = {}
    result = await connection.stream(select(audit_event).order_by(audit_event.c.seq))
    async for found in result:
        row = dict(found._mapping)
        seq = row["seq"]
        if seq != expected:
            return Verification(
                False,
                checked,
                0,
                expected if seq < expected else seq,
                f"entry {expected} is missing or out of order",
            )
        if bytes(row["prev_hash"]) != previous or bytes(row["hash"]) != chain_hash(previous, row):
            return Verification(False, checked, 0, seq, f"entry {seq} does not match the chain")
        previous = bytes(row["hash"])
        hashes[seq] = previous
        expected, checked = seq + 1, checked + 1
    checkpoints = (
        await connection.execute(select(audit_checkpoint).order_by(audit_checkpoint.c.seq))
    ).all()
    for point in checkpoints:
        mark = dict(point._mapping)
        authentic = hmac.compare_digest(
            bytes(mark["mac"]), key.mac(mark["seq"], bytes(mark["hash"]), mark["time"])
        )
        if not authentic:
            return Verification(
                False,
                checked,
                len(checkpoints),
                mark["seq"],
                f"the checkpoint at {mark['seq']} is not authentic",
            )
        if mark["seq"] > checked:
            return Verification(
                False,
                checked,
                len(checkpoints),
                checked + 1,
                f"entries after {checked} are missing (checkpoint at {mark['seq']})",
            )
        if hashes[mark["seq"]] != bytes(mark["hash"]):
            return Verification(
                False,
                checked,
                len(checkpoints),
                mark["seq"],
                f"entry {mark['seq']} differs from its checkpoint",
            )
    return Verification(True, checked, len(checkpoints))


async def verify_and_record(
    connection: AsyncConnection, key: CheckpointKey, actor: Actor, auth: Auth
) -> Verification:
    """Verify, then record the result as `audit.verified` (audit.md, "Tamper evidence")."""
    result = await verify(connection, key)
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
log = get_logger(__name__)


async def daily_checkpoints(
    database: Database, key: CheckpointKey, *, interval: float = DAY
) -> None:
    """Record a checkpoint now and then every `interval` seconds, for as long as the service
    runs (audit.md, "Tamper evidence": every day). A failed checkpoint is logged and retried at
    the next interval; the task ends only when it is cancelled."""
    while True:
        try:
            async with database.transaction() as connection:
                seq = await checkpoint(connection, key)
            log.info("audit.checkpointed", "Audit checkpoint recorded", seq=seq)
        except Exception as error:  # the next interval tries again
            log.error("audit.checkpoint_failed", "Audit checkpoint not recorded", error=error)
        await asyncio.sleep(interval)
