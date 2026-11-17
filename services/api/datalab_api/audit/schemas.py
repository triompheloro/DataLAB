# SPDX-License-Identifier: AGPL-3.0-or-later
"""Types of the audit module (audit.md, "Entry format")."""

import uuid
from dataclasses import dataclass, field
from typing import Final, Literal

from datalab_common.errors import InternalError

ActorType = Literal["user", "system", "scheduler", "operator"]
AuthMethod = Literal["session", "api_token", "sandbox_token", "service"]
Outcome = Literal["success", "denied", "error"]
OUTCOMES: Final = ("success", "denied", "error")


class AuditError(InternalError):
    """An entry cannot be written: the action it records fails with it."""


@dataclass(frozen=True)
class Actor:
    type: ActorType
    id: uuid.UUID | None = None

    @classmethod
    def user(cls, user_id: uuid.UUID) -> Actor:
        return cls("user", user_id)

    @classmethod
    def system(cls) -> Actor:
        return cls("system")

    @classmethod
    def scheduler(cls) -> Actor:
        return cls("scheduler")

    @classmethod
    def operator(cls) -> Actor:
        return cls("operator")


@dataclass(frozen=True)
class Auth:
    method: AuthMethod
    token_id: uuid.UUID | None = None

    @classmethod
    def session(cls) -> Auth:
        return cls("session")

    @classmethod
    def api_token(cls, token_id: uuid.UUID) -> Auth:
        return cls("api_token", token_id)

    @classmethod
    def sandbox_token(cls) -> Auth:
        return cls("sandbox_token")

    @classmethod
    def service(cls) -> Auth:
        return cls("service")


@dataclass(frozen=True)
class Entry:
    """What a module tells the writer; the writer adds time, sequence, correlation and chain."""

    event: str
    actor: Actor
    auth: Auth
    outcome: Outcome = "success"
    workspace_id: uuid.UUID | None = None
    object_type: str | None = None
    object_id: uuid.UUID | None = None
    details: dict[str, object] = field(default_factory=dict)
    source_addr: str | None = None
    on_behalf_of: uuid.UUID | None = None
