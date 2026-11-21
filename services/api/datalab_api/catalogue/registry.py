# SPDX-License-Identifier: AGPL-3.0-or-later
"""The object type registry (WP-M1-13; #63, decision 8).

A module registers its type with what the catalogue cannot do for it: copying its own rows when
an object is duplicated, and removing its rows and files when one is purged. Without a
`duplicate`, the type cannot be duplicated (409); without a `purge`, only the common row and what
hangs on it are removed. The application's registry is `app.state.object_types`.
"""

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from sqlalchemy.ext.asyncio import AsyncConnection

from datalab_api.db.tables import OBJECT_TYPES

# (connection, source id, copy id): the copy's common row already exists.
Duplicate = Callable[[AsyncConnection, uuid.UUID, uuid.UUID], Awaitable[None]]
# (connection, object id): before the common row is deleted.
Purge = Callable[[AsyncConnection, uuid.UUID], Awaitable[None]]


@dataclass(frozen=True)
class TypeBehaviour:
    duplicate: Duplicate | None = None
    purge: Purge | None = None


@dataclass
class Registry:
    types: dict[str, TypeBehaviour] = field(default_factory=dict)

    def register(self, object_type: str, behaviour: TypeBehaviour) -> None:
        if object_type not in OBJECT_TYPES:
            raise ValueError(f"unknown object type {object_type!r}")
        if object_type in self.types:
            raise ValueError(f"object type {object_type!r} is already registered")
        self.types[object_type] = behaviour

    def behaviour(self, object_type: str) -> TypeBehaviour:
        return self.types.get(object_type, TypeBehaviour())
