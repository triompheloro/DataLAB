# SPDX-License-Identifier: AGPL-3.0-or-later
"""Request and response types of the catalogue (resources.md, "Workspaces")."""

import uuid
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints

Role = Literal["administrator", "editor", "viewer"]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Description = Annotated[str, StringConstraints(max_length=2000)]


class Workspace(BaseModel):
    """A workspace the caller belongs to, with the caller's role in it."""

    id: uuid.UUID
    name: str
    description: str
    is_personal: bool
    default_theme: str | None = None
    my_role: Role
    etag: str


class Workspaces(BaseModel):
    items: list[Workspace]
    next_cursor: str | None = None


class WorkspaceRequest(BaseModel):
    """`POST /workspaces` (FR-WS-022)."""

    model_config = ConfigDict(extra="forbid")

    name: Name
    description: Description = ""
