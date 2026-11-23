# SPDX-License-Identifier: AGPL-3.0-or-later
"""Request and response types of users and groups (resources.md, "Users and groups"; #57) and of
the allowed outgoing destinations (#70)."""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from datalab_common import egress
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

AttributeName = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,62}$")]
AttributeValue = Annotated[str, StringConstraints(max_length=500)]
GroupName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class Group(BaseModel):
    id: uuid.UUID
    name: str
    origin: Literal["local", "federated"]


class UserAdministration(BaseModel):
    """What only a platform administrator reads of a person (SCR-ADM-05; #132)."""

    origin: Literal["local", "federated"]
    # The person's groups, by name.
    groups: list[Group]
    # Null for a person who never signed in, such as one invited and not signed in yet.
    last_sign_in_at: datetime | None


class DirectoryUser(BaseModel):
    """A person of the directory: what others may know of them (privacy.md)."""

    id: uuid.UUID
    email: str
    display_name: str
    status: Literal["active", "deactivated"]
    is_platform_admin: bool
    # Given to a platform administrator only; null for anyone else.
    administration: UserAdministration | None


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


Host = Annotated[str, StringConstraints(min_length=1, max_length=255)]
Port = Annotated[int, Field(ge=1, le=65535)]


class NetworkDestination(BaseModel):
    """An allowed outgoing destination: a host name or an address range, with its ports, for
    one purpose (NFR-SEC-022; #70, decision 10)."""

    model_config = ConfigDict(extra="forbid")

    purpose: egress.Purpose
    host: Host
    ports: Annotated[list[Port], Field(min_length=1, max_length=20)]

    @field_validator("host")
    @classmethod
    def _host(cls, value: str) -> str:
        if egress.network_of(value) is None and not egress.is_host_name(value):
            raise ValueError("a host name or an address range")
        return value


class NetworkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: Annotated[list[NetworkDestination], Field(max_length=200)]

    @field_validator("items")
    @classmethod
    def _once(cls, value: list[NetworkDestination]) -> list[NetworkDestination]:
        keys = [(item.purpose, egress.normal(item.host)) for item in value]
        if len(set(keys)) != len(keys):
            raise ValueError("each purpose and host once")
        return value


class NetworkDestinationOut(BaseModel):
    purpose: egress.Purpose
    host: str
    ports: list[int]
    source: Literal["operator", "administrator"]


class NetworkDestinations(BaseModel):
    items: list[NetworkDestinationOut]
    etag: str


# Platform settings (resources.md, "Platform administration"; FR-WS-022). Other settings come
# with their work packages.
WorkspaceCreation = Literal["everyone", "platform_admins"]


class PlatformSettings(BaseModel):
    workspace_creation: WorkspaceCreation
    etag: str


class PlatformSettingsChange(BaseModel):
    """`PATCH /admin/settings`: a setting given changes; given as null, it returns to its
    default."""

    model_config = ConfigDict(extra="forbid")

    workspace_creation: WorkspaceCreation | None = None


class WorkspaceAdministrator(BaseModel):
    principal_id: uuid.UUID
    principal_type: Literal["user", "group"]
    name: str


class AdminWorkspace(BaseModel):
    """A workspace as a platform administrator sees it: never its content (NFR-SEC-041)."""

    id: uuid.UUID
    name: str
    is_personal: bool
    administrators: list[WorkspaceAdministrator]
    # The members as `GET /workspaces/{id}/members` lists them: people and groups.
    member_count: int


class AdminWorkspaces(BaseModel):
    items: list[AdminWorkspace]
    next_cursor: str | None = None
