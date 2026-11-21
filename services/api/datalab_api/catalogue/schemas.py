# SPDX-License-Identifier: AGPL-3.0-or-later
"""Request and response types of the catalogue (resources.md, "Workspaces")."""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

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


# --- The catalogue (WP-M1-13; #63) ----------------------------------------------------------

FolderName = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=200, pattern=r"^[^/\x00-\x1f\x7f]+$"
    ),
]
ObjectName = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=200, pattern=r"^[^\x00-\x1f\x7f]+$"
    ),
]
ObjectDescription = Annotated[str, StringConstraints(max_length=10_000)]
Tag = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Permission = Literal["view", "edit", "manage"]


class Folder(BaseModel):
    id: uuid.UUID
    workspace_id: uuid.UUID
    parent_id: uuid.UUID | None
    name: str
    link: str
    etag: str
    my_permission: Permission


class Folders(BaseModel):
    items: list[Folder]
    # Absent on the last page (conventions.md, "Collections"); nulls elsewhere stay.
    next_cursor: str | None = Field(default=None, exclude_if=lambda value: value is None)


class FolderRequest(BaseModel):
    """`POST /folders`: a folder at the workspace root, or in `parent_id`."""

    model_config = ConfigDict(extra="forbid")

    workspace_id: uuid.UUID
    parent_id: uuid.UUID | None = None
    name: FolderName


class FolderChange(BaseModel):
    """`PATCH /folders/{id}`: a new name, a new parent (null: the root), or both."""

    model_config = ConfigDict(extra="forbid")

    name: FolderName | None = None
    parent_id: uuid.UUID | None = None


class CatalogueObject(BaseModel):
    """The common envelope of every object (conventions.md, "Resource shape")."""

    id: uuid.UUID
    type: str
    workspace_id: uuid.UUID
    folder_id: uuid.UUID | None
    name: str
    description: str
    tags: list[str]
    owner_id: uuid.UUID
    created_at: datetime
    updated_at: datetime
    link: str
    etag: str
    # None only in the answer to a change after which the caller keeps no access.
    my_permission: Permission | None
    # Information for the interface, never a decision; capabilities arrive in M7.
    my_capabilities: list[str] = Field(default_factory=list)


class CatalogueObjects(BaseModel):
    items: list[CatalogueObject]
    next_cursor: str | None = Field(default=None, exclude_if=lambda value: value is None)


class ObjectChange(BaseModel):
    """`PATCH /objects/{id}`; `folder_id` null moves to the workspace root."""

    model_config = ConfigDict(extra="forbid")

    name: ObjectName | None = None
    description: ObjectDescription | None = None
    tags: Annotated[list[Tag], Field(max_length=50)] | None = None
    folder_id: uuid.UUID | None = None
    owner_id: uuid.UUID | None = None


class DuplicateRequest(BaseModel):
    """`POST /objects/{id}/duplicate`: into a folder of the same workspace, or the root of
    another one the caller may edit."""

    model_config = ConfigDict(extra="forbid")

    workspace_id: uuid.UUID | None = None
    folder_id: uuid.UUID | None = None


class GrantItem(BaseModel):
    """One direct grant on an object or a folder (FR-WS-032)."""

    model_config = ConfigDict(extra="forbid")

    principal_id: uuid.UUID
    principal_type: Literal["user", "group"]
    level: Permission


class Grants(BaseModel):
    items: list[GrantItem]
    etag: str


class GrantsRequest(BaseModel):
    """`PUT …/permissions`: the whole list, which replaces the current one."""

    model_config = ConfigDict(extra="forbid")

    items: Annotated[list[GrantItem], Field(max_length=200)]


class BinItem(BaseModel):
    """A deleted object in its workspace's recycle bin (FR-VER-004)."""

    id: uuid.UUID
    type: str
    name: str
    folder_id: uuid.UUID | None
    owner_id: uuid.UUID
    deleted_at: datetime
    purge_at: datetime


class BinItems(BaseModel):
    items: list[BinItem]
    next_cursor: str | None = Field(default=None, exclude_if=lambda value: value is None)
