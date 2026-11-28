# SPDX-License-Identifier: AGPL-3.0-or-later
"""Request and response types of the documents module (resources.md, "Documents")."""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints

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
