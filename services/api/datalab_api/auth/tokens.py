# SPDX-License-Identifier: AGPL-3.0-or-later
"""Personal API tokens (authentication.md, "Tokens"; FR-WS-007, NFR-SEC-003; #37).

- **Value:** `dlp_` and 256 random bits in base64url without padding (43 characters). It is
  shown once, at creation; PostgreSQL keeps only its SHA-256.
- **Use:** `Authorization: Bearer dlp_…`. The token is found by its hash through the unique
  index, then compared with the stored hash in constant time. A revoked or expired token, a token
  of a deactivated user and a token used from outside its address range are all refused with the
  same answer as an unknown one; a refusal of a token that exists is audited.
- **Rights:** a token acts as its owner at the moment of the request, never more, and only for
  what its scopes allow.
"""

import base64
import hmac
import ipaddress
import re
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final, Literal

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from datalab_api.auth.sessions import digest
from datalab_api.db.tables import api_token
from datalab_api.db.tables import user as user_table

PREFIX: Final = "dlp_"
VALUE: Final = re.compile(r"dlp_[A-Za-z0-9_-]{43}")
TOKEN_BYTES: Final = 32
SCOPES: Final = ("read", "write", "run", "admin")
Scope = Literal["read", "write", "run", "admin"]
# The last use is written at most this often, not on every request.
TOUCH_SECONDS: Final = 60
MAX_LIFETIME: Final = timedelta(days=365)


def new_value() -> str:
    return PREFIX + base64.urlsafe_b64encode(secrets.token_bytes(TOKEN_BYTES)).rstrip(b"=").decode()


@dataclass(frozen=True)
class Use:
    """A token that authenticated a request."""

    token_id: uuid.UUID
    user_id: uuid.UUID
    is_platform_admin: bool
    scopes: frozenset[str]
    workspace_id: uuid.UUID | None


@dataclass(frozen=True)
class Rejected:
    """A token that exists but may not be used; `reason` is for the audit log."""

    token_id: uuid.UUID
    reason: Literal["revoked", "expired", "deactivated", "address"]


def _in_range(address: str | None, allowed: object) -> bool:
    if allowed is None:
        return True
    if address is None:
        return False
    return ipaddress.ip_address(address) in ipaddress.ip_network(str(allowed))


async def authenticate(
    connection: AsyncConnection, value: str, *, now: datetime, address: str | None
) -> Use | Rejected | None:
    """The token of this value; None when it is malformed or unknown."""
    if not VALUE.fullmatch(value):
        return None
    hashed = digest(value)
    found = (
        await connection.execute(
            select(
                api_token.c.id,
                api_token.c.user_id,
                api_token.c.token_hash,
                api_token.c.scopes,
                api_token.c.workspace_id,
                api_token.c.allowed_range,
                api_token.c.expires_at,
                api_token.c.last_used_at,
                api_token.c.revoked_at,
                user_table.c.status,
                user_table.c.is_platform_admin,
            )
            .join(user_table, user_table.c.id == api_token.c.user_id)
            .where(api_token.c.token_hash == hashed)
        )
    ).first()
    if found is None or not hmac.compare_digest(found.token_hash, hashed):
        return None
    if found.revoked_at is not None:
        return Rejected(found.id, "revoked")
    if found.expires_at <= now:
        return Rejected(found.id, "expired")
    if found.status != "active":
        return Rejected(found.id, "deactivated")
    if not _in_range(address, found.allowed_range):
        return Rejected(found.id, "address")
    if found.last_used_at is None or now - found.last_used_at >= timedelta(seconds=TOUCH_SECONDS):
        await connection.execute(
            update(api_token).where(api_token.c.id == found.id).values(last_used_at=now)
        )
    return Use(
        found.id,
        found.user_id,
        found.is_platform_admin,
        frozenset(found.scopes),
        found.workspace_id,
    )
