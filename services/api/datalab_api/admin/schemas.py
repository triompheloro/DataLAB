# SPDX-License-Identifier: AGPL-3.0-or-later
"""Request and response types of users and groups (resources.md, "Users and groups"; #57)."""

import uuid
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

AttributeName = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,62}$")]
AttributeValue = Annotated[str, StringConstraints(max_length=500)]
GroupName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class DirectoryUser(BaseModel):
    """A person of the directory: what others may know of them (privacy.md)."""

    id: uuid.UUID
    email: str
    display_name: str
    status: Literal["active", "deactivated"]
    is_platform_admin: bool


class DirectoryUsers(BaseModel):
    items: list[DirectoryUser]
    next_cursor: str | None = None


class UserChange(BaseModel):
    """`PATCH /users/{id}`: attributes; null removes one. The platform flag is changed at the
    identity server (#57, decision 17)."""

    model_config = ConfigDict(extra="forbid")

    attributes: (
        Annotated[dict[AttributeName, AttributeValue | None], Field(max_length=100)] | None
    ) = None


class Reassignment(BaseModel):
    """`POST /users/{id}/reassign`: the user who becomes the owner (FR-WS-021)."""

    model_config = ConfigDict(extra="forbid")

    owner_id: uuid.UUID


class Reassigned(BaseModel):
    count: int


class Group(BaseModel):
    id: uuid.UUID
    name: str
    origin: Literal["local", "federated"]


class Groups(BaseModel):
    items: list[Group]
    next_cursor: str | None = None


class GroupRequest(BaseModel):
    """`POST /groups` and `PATCH /groups/{id}`: a local group's name."""

    model_config = ConfigDict(extra="forbid")

    name: GroupName


Email = Annotated[
    str,
    StringConstraints(strip_whitespace=True, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$"),
]
DisplayName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class InvitationRequest(BaseModel):
    """`POST /users/invitations`: who is invited (FR-WS-020; #57, decision 15)."""

    model_config = ConfigDict(extra="forbid")

    email: Email
    display_name: DisplayName


class Invitation(BaseModel):
    """The new account, and its temporary password, shown this once."""

    user: DirectoryUser
    temporary_password: str
