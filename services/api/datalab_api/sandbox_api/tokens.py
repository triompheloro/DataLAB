# SPDX-License-Identifier: AGPL-3.0-or-later
"""The sandbox token (authentication.md, "Tokens"; sandbox.md, "Data access from a sandbox").

A signed token (`auth.signed`) with the audience `sandbox`, for 15 minutes, bound to the running
user (its subject), the workspace, the object and the sandbox. Only the sandbox listener accepts
it; the main API does not know its shape and refuses it.
"""

import uuid
from datetime import datetime, timedelta
from typing import Final

from datalab_api.auth import service as auth
from datalab_api.sandbox_api.schemas import Subject

LIFETIME: Final = timedelta(minutes=15)
SANDBOX_ID: Final = "sandbox"
WORKSPACE: Final = "workspace"
OBJECT: Final = "object"


def issue(keys: auth.signed.SigningKeys, issuer: str, subject: Subject, now: datetime) -> str:
    return auth.signed.issue(
        keys,
        issuer=issuer,
        audience="sandbox",
        subject=str(subject.user_id),
        lifetime=LIFETIME,
        now=now,
        bindings={
            WORKSPACE: str(subject.workspace_id),
            OBJECT: str(subject.object_id),
            SANDBOX_ID: subject.sandbox_id,
        },
    )


def verify(keys: auth.signed.SigningKeys, issuer: str, token: str, now: datetime) -> Subject:
    """The subject of a valid sandbox token; SignedTokenError (with its reason) otherwise."""
    claims = auth.signed.verify(keys, token, issuer=issuer, audience="sandbox", now=now)
    try:
        return Subject(
            user_id=uuid.UUID(claims.subject),
            workspace_id=uuid.UUID(str(claims.bindings[WORKSPACE])),
            object_id=uuid.UUID(str(claims.bindings[OBJECT])),
            sandbox_id=_sandbox_id(claims.bindings[SANDBOX_ID]),
        )
    except (KeyError, ValueError, TypeError):
        raise auth.signed.SignedTokenError("malformed") from None


def _sandbox_id(value: object) -> str:
    text = str(value)
    if len(text) != 32 or text.strip("0123456789abcdef"):
        raise ValueError("a sandbox identifier is 32 hexadecimal characters")
    return text
