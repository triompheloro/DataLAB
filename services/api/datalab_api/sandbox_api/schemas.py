# SPDX-License-Identifier: AGPL-3.0-or-later
"""Types of the sandbox module (resources.md, "Sandbox listener")."""

import uuid
from dataclasses import dataclass, field

from pydantic import BaseModel


@dataclass(frozen=True)
class Subject:
    """What a sandbox token is bound to (authentication.md, "Tokens"): the running user, the
    workspace and the object (notebook, job or task), and the sandbox itself."""

    user_id: uuid.UUID
    workspace_id: uuid.UUID
    object_id: uuid.UUID
    sandbox_id: str


class Context(BaseModel):
    """`GET /sandbox/v1/context`: whom the sandbox runs for."""

    user_id: uuid.UUID
    workspace_id: uuid.UUID
    object_id: uuid.UUID
    sandbox_id: str


@dataclass(frozen=True)
class TaskResult:
    """What the built-in task returned: its result, and the context it was given by the
    listener, which shows that its credential and its network work."""

    sandbox_id: uuid.UUID
    result: str
    context: dict[str, str] = field(default_factory=dict)
