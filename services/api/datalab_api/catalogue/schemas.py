# SPDX-License-Identifier: AGPL-3.0-or-later
"""Request and response types of the catalogue (resources.md, "Workspaces")."""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator

Role = Literal["administrator", "editor", "viewer"]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Description = Annotated[str, StringConstraints(max_length=2000)]


class WorkspaceDetails(BaseModel):
    """A workspace the caller belongs to, with the caller's role in it."""

    id: uuid.UUID
    name: str
    description: str
    is_personal: bool
    my_role: Role
    etag: str


class Workspaces(BaseModel):
    items: list[WorkspaceDetails]
    next_cursor: str | None = None


class WorkspaceChange(BaseModel):
    """`PATCH /workspaces/{id}`, merge-patch: a field given changes; `description: null` clears
    it. The name cannot be cleared (#57, decision 9)."""

    model_config = ConfigDict(extra="forbid")

    name: Name | None = None
    description: Description | None = None


class WorkspaceRequest(BaseModel):
    """`POST /workspaces` (FR-WS-022)."""

    model_config = ConfigDict(extra="forbid")

    name: Name
    description: Description = ""


class Member(BaseModel):
    """A user or a group with a role in a workspace (FR-WS-023)."""

    principal_id: uuid.UUID
    principal_type: Literal["user", "group"]
    name: str
    role: Role


class Members(BaseModel):
    items: list[Member]
    next_cursor: str | None = None


class MemberRequest(BaseModel):
    """`PUT /workspaces/{id}/members/{principal_id}`: add a member or change their role."""

    model_config = ConfigDict(extra="forbid")

    principal_type: Literal["user", "group"]
    role: Role


SecretName = Annotated[str, StringConstraints(pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,99}$")]


class Secret(BaseModel):
    """A workspace secret as it can be read: its name and dates, never its value (FR-NB-046)."""

    name: str
    created_at: datetime
    updated_at: datetime


class Secrets(BaseModel):
    items: list[Secret]
    next_cursor: str | None = None


class SecretRequest(BaseModel):
    """`PUT /workspaces/{id}/secrets/{name}`: the value, written and never read back."""

    model_config = ConfigDict(extra="forbid")

    value: Annotated[str, StringConstraints(min_length=1, max_length=65536)]

    @field_validator("value")
    @classmethod
    def at_most_64_kib(cls, value: str) -> str:
        """64 KiB of UTF-8, not of characters (#57, decision 12)."""
        if len(value.encode()) > 65536:
            raise ValueError("too long")
        return value
