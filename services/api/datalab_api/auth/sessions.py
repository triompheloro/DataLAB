# SPDX-License-Identifier: AGPL-3.0-or-later
"""Server-side sessions (authentication.md, "Sessions"; FR-WS-005).

- The identifier is 256 random bits, in the cookie `__Host-dl_session` (HttpOnly, Secure,
  SameSite=Lax, Path=/). PostgreSQL keeps only its SHA-256.
- A session ends after the idle time without a request, at its maximum lifetime, or when it is
  revoked; a deactivated user's sessions stop working at once.
- The request forgery token is derived from the identifier, so it is bound to the session and
  changes with it. It is given to the page in the readable cookie `__Host-dl_csrf` and must come
  back in the `X-DL-CSRF` header of every state-changing request, whose `Origin` must be the
  public address.
"""

import base64
import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final, Literal

from datalab_common import envelope
from datalab_common.config import SecretValue
from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from datalab_api.db.encryption import DatabaseKeys
from datalab_api.db.tables import session as session_table
from datalab_api.db.tables import user as user_table

COOKIE: Final = "__Host-dl_session"
CSRF_COOKIE: Final = "__Host-dl_csrf"
CSRF_HEADER: Final = "X-DL-CSRF"
TOKEN_BYTES: Final = 32
# Activity is written at most this often, not on every request.
TOUCH_SECONDS: Final = 60


def new_token() -> str:
    return base64.urlsafe_b64encode(secrets.token_bytes(TOKEN_BYTES)).rstrip(b"=").decode()


def digest(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


def csrf_token(token: str) -> str:
    """The request forgery token of a session: not the identifier, and useless without it."""
    derived = hashlib.sha256(b"datalab csrf\x00" + token.encode()).digest()
    return base64.urlsafe_b64encode(derived).rstrip(b"=").decode()


def csrf_matches(token: str, sent: str | None) -> bool:
    return sent is not None and hmac.compare_digest(csrf_token(token).encode(), sent.encode())


@dataclass(frozen=True)
class Lifetimes:
    idle: timedelta
    maximum: timedelta


@dataclass(frozen=True)
class Current:
    """The session of a request and its user."""

    session_id: uuid.UUID
    user_id: uuid.UUID
    is_platform_admin: bool
    authenticated_at: datetime
    two_factor: bool


@dataclass(frozen=True)
class Opened:
    session_id: uuid.UUID
    token: str


async def open_session(
    connection: AsyncConnection,
    *,
    user_id: uuid.UUID,
    method: str,
    two_factor: bool,
    idp_session_id: str | None,
    address: str | None,
    user_agent: str | None,
    now: datetime,
    lifetimes: Lifetimes,
    id_token: SecretValue | None = None,
    masters: envelope.MasterKeys | None = None,
) -> Opened:
    token = new_token()
    session_id = uuid.uuid7()
    await connection.execute(
        insert(session_table).values(
            id=session_id,
            user_id=user_id,
            token_hash=digest(token),
            idp_session_id=idp_session_id,
            auth_method=method,
            two_factor=two_factor,
            authenticated_at=now,
            address=address,
            user_agent=(user_agent or "")[:512] or None,
            created_at=now,
            last_activity_at=now,
            expires_at=now + lifetimes.maximum,
            id_token=await _sealed(connection, masters, session_id, id_token),
        )
    )
    return Opened(session_id, token)


async def current(
    connection: AsyncConnection, token: str, *, now: datetime, lifetimes: Lifetimes
) -> Current | None:
    """The live session of this identifier, its activity brought up to date; None when there
    is none: unknown, revoked, idle too long, past its maximum lifetime, or of a deactivated
    user."""
    found = (
        await connection.execute(
            select(
                session_table.c.id,
                session_table.c.user_id,
                session_table.c.last_activity_at,
                session_table.c.authenticated_at,
                session_table.c.two_factor,
                user_table.c.is_platform_admin,
            )
            .join(user_table, user_table.c.id == session_table.c.user_id)
            .where(
                session_table.c.token_hash == digest(token),
                session_table.c.revoked_at.is_(None),
                session_table.c.expires_at > now,
                session_table.c.last_activity_at > now - lifetimes.idle,
                user_table.c.status == "active",
            )
        )
    ).first()
    if found is None:
        return None
    if now - found.last_activity_at >= timedelta(seconds=TOUCH_SECONDS):
        await connection.execute(
            update(session_table).where(session_table.c.id == found.id).values(last_activity_at=now)
        )
    return Current(
        found.id, found.user_id, found.is_platform_admin, found.authenticated_at, found.two_factor
    )


async def renew(
    connection: AsyncConnection,
    session_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    two_factor: bool,
    now: datetime,
    id_token: SecretValue | None = None,
    masters: envelope.MasterKeys | None = None,
) -> Opened | None:
    """After a re-authentication: a new identifier for the same live session of this user, with
    its authentication time and second factor brought up to date; None when the session has
    ended or belongs to someone else."""
    token = new_token()
    renewed = await connection.execute(
        update(session_table)
        .where(
            session_table.c.id == session_id,
            session_table.c.user_id == user_id,
            session_table.c.revoked_at.is_(None),
            session_table.c.expires_at > now,
        )
        .values(
            token_hash=digest(token),
            authenticated_at=now,
            two_factor=two_factor,
            last_activity_at=now,
            id_token=await _sealed(connection, masters, session_id, id_token),
        )
    )
    return Opened(session_id, token) if renewed.rowcount == 1 else None


# The identity token of a session (authentication.md, "Identity token at sign-out"): sealed for
# the platform, bound to the session's row, kept only to name the session at sign-out.
SEALED_FIELD: Final = "session.id_token"
SEALED_SCOPE: Final = envelope.Scope(None)


async def _sealed(
    connection: AsyncConnection,
    masters: envelope.MasterKeys | None,
    session_id: uuid.UUID,
    id_token: SecretValue | None,
) -> bytes | None:
    """The token sealed, or nothing when there is none or no master key: never in clear."""
    if id_token is None or masters is None:
        return None
    sealer = envelope.Envelope(masters, DatabaseKeys(connection))
    return await sealer.encrypt(SEALED_SCOPE, SEALED_FIELD, session_id, id_token)


async def identity_token(
    connection: AsyncConnection, masters: envelope.MasterKeys | None, session_id: uuid.UUID
) -> SecretValue | None:
    """The identity token kept for a session; None when there is none or it cannot be opened
    (a retired master key): sign-out then goes on without naming the session."""
    blob = (
        await connection.execute(
            select(session_table.c.id_token).where(session_table.c.id == session_id)
        )
    ).scalar_one_or_none()
    if blob is None or masters is None:
        return None
    sealer = envelope.Envelope(masters, DatabaseKeys(connection))
    try:
        return await sealer.decrypt(SEALED_SCOPE, SEALED_FIELD, session_id, bytes(blob))
    except envelope.DecryptionError, envelope.MasterKeyError:
        return None


async def revoke(connection: AsyncConnection, session_id: uuid.UUID, *, now: datetime) -> bool:
    """End a session now, and forget its identity token; False when it had already ended."""
    ended = await connection.execute(
        update(session_table)
        .where(session_table.c.id == session_id, session_table.c.revoked_at.is_(None))
        .values(revoked_at=now, id_token=None)
    )
    return ended.rowcount == 1


async def ended(
    connection: AsyncConnection, session_id: uuid.UUID, *, now: datetime, lifetimes: Lifetimes
) -> Literal["revoked", "deactivated", "expired"] | None:
    """Why a session is no longer live, or None while it is: for a server event stream, which
    checks it by identifier, so that a re-authentication's new token keeps it open, and without
    touching its activity, so that an open tab does not keep an idle session alive."""
    found = (
        await connection.execute(
            select(
                session_table.c.revoked_at,
                session_table.c.expires_at,
                session_table.c.last_activity_at,
                user_table.c.status,
            )
            .join(user_table, user_table.c.id == session_table.c.user_id)
            .where(session_table.c.id == session_id)
        )
    ).first()
    if found is None or found.revoked_at is not None:
        return "revoked"
    if found.status != "active":
        return "deactivated"
    if found.expires_at <= now or found.last_activity_at <= now - lifetimes.idle:
        return "expired"
    return None
