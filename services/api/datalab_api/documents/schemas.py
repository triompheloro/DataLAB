# SPDX-License-Identifier: AGPL-3.0-or-later
"""Request and response types of the documents module (resources.md, "Documents")."""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from datalab_api.catalogue import schemas as catalogue

Access = Literal["read", "write"]
Kind = Annotated[str, StringConstraints(max_length=100)]


class DocumentRequest(BaseModel):
    """`POST /documents`: a new, empty document of a kind, in a folder or at the root of a
    workspace."""

    model_config = ConfigDict(extra="forbid")

    kind: Kind
    name: catalogue.Name
    workspace_id: uuid.UUID
    folder_id: uuid.UUID | None = None


class Document(BaseModel):
    """A document as it was created: its catalogue object's place and the caller's level."""

    id: uuid.UUID
    kind: str
    name: str
    workspace_id: uuid.UUID
    folder_id: uuid.UUID | None
    my_permission: Literal["view", "edit", "manage"]


class DocumentTokenRequest(BaseModel):
    """`POST /documents/{id}/token`: the access the token is for."""

    model_config = ConfigDict(extra="forbid")

    access: Access


class DocumentToken(BaseModel):
    """A document token for the sync channel (authentication.md, "Tokens"): the signed token, the
    instant it expires, and the access it grants."""

    token: str
    expires_at: datetime
    access: Access


class Version(BaseModel):
    """One entry of a document's history (FR-VER-001)."""

    number: int
    kind: Literal["automatic", "named"]
    name: str | None
    is_published: bool
    authors: list[uuid.UUID]
    at: datetime


class VersionPage(BaseModel):
    """A page of the history, newest first; `published_number` is the version viewers read."""

    items: list[Version]
    published_number: int | None
    next_cursor: str | None = Field(default=None, exclude_if=lambda value: value is None)


class VersionRequest(BaseModel):
    """`POST /documents/{id}/versions`: name the draft as it is now."""

    model_config = ConfigDict(extra="forbid")

    name: catalogue.Name


class Change(BaseModel):
    """What differs at one anchor between two versions (`dl-doc` `diff`)."""

    path: str
    change: Literal["added", "removed", "changed"]


class Comparison(BaseModel):
    """What `GET .../versions/{n}/diff` returns: the changes from `against` to the version."""

    changes: list[Change]


class Problem(BaseModel):
    """Something that blocks publishing: where and why, as stable words."""

    path: str
    code: str


class Validation(BaseModel):
    """What `POST .../validate` returns: no problem means the draft can be published."""

    problems: list[Problem]


class Command(BaseModel):
    """A restore or a discard, which the sync service carries out: `pending`, then `done` with the
    number of the version it made, or `failed` with a stable reason (WP-M1-41)."""

    id: uuid.UUID
    kind: Literal["restore", "discard"]
    state: Literal["pending", "done", "failed"]
    version: int | None
    reason: str | None
