# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the API service tells the query service about the caller, on every call.

The query service never opens the catalogue (query-engine.md, Principles 1): the API service
resolves the caller, the workspace and the capabilities, checks the permission, and passes the
result here. The context is data, not a credential; it is only ever sent over the internal
network to the query service.
"""

import uuid

from pydantic import BaseModel, ConfigDict


class QueryContext(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    user_id: uuid.UUID
    workspace_id: uuid.UUID
    group_ids: tuple[uuid.UUID, ...] = ()
    capabilities: tuple[str, ...] = ()
