# SPDX-License-Identifier: AGPL-3.0-or-later
"""The security context and the vocabulary of decisions (authorization.md, "Vocabulary"; #49).

Only `authz` builds a context: its constructor needs a key private to this module, which is not
kept in the context, so neither another construction nor `dataclasses.replace` can make one; its
mappings are read-only. The module boundary lint keeps other modules from importing this file
(they reach it through `authz.service`).
"""

import uuid
from collections.abc import Mapping
from dataclasses import InitVar, dataclass, field
from types import MappingProxyType
from typing import Final, Literal

from datalab_api.audit.schemas import Auth

Level = Literal["view", "edit", "manage"]
Role = Literal["viewer", "editor", "administrator"]
Scope = Literal["read", "write", "run", "admin"]
LEVEL_RANK: Final[dict[str, int]] = {"view": 0, "edit": 1, "manage": 2}
# A role's default level on everything in its workspace (authorization.md, "Workspace roles").
ROLE_LEVEL: Final[dict[str, Level]] = {
    "viewer": "view",
    "editor": "edit",
    "administrator": "manage",
}
_KEY: Final = object()


@dataclass(frozen=True, kw_only=True)
class SecurityContext:
    """Who is acting, by which authentication, with which groups, attributes and roles."""

    key: InitVar[object]
    user_id: uuid.UUID
    group_ids: frozenset[uuid.UUID]
    is_platform_admin: bool
    # The highest role per workspace, direct or through a group.
    roles: Mapping[uuid.UUID, Role]
    # The workspaces the caller can reach at all: roles and grants, within a token's binding. The
    # transactions of the request are scoped to them (row-level security, #49 decision 13).
    workspaces: frozenset[uuid.UUID]
    auth: Auth
    attributes: Mapping[str, str] = field(default_factory=dict)
    # A personal token's scopes and workspace binding; None with a session.
    token_scopes: frozenset[str] | None = None
    token_workspace_id: uuid.UUID | None = None
    on_behalf_of: uuid.UUID | None = None

    def __post_init__(self, key: object) -> None:
        if key is not _KEY:
            raise TypeError("a security context is built by authz only")

    @property
    def principals(self) -> frozenset[uuid.UUID]:
        return self.group_ids | {self.user_id}


def build(
    *,
    user_id: uuid.UUID,
    group_ids: frozenset[uuid.UUID],
    is_platform_admin: bool,
    roles: Mapping[uuid.UUID, Role],
    workspaces: frozenset[uuid.UUID],
    auth: Auth,
    attributes: Mapping[str, str],
    token_scopes: frozenset[str] | None,
    token_workspace_id: uuid.UUID | None,
) -> SecurityContext:
    return SecurityContext(
        key=_KEY,
        user_id=user_id,
        group_ids=group_ids,
        is_platform_admin=is_platform_admin,
        roles=MappingProxyType(dict(roles)),
        workspaces=workspaces,
        auth=auth,
        attributes=MappingProxyType(dict(attributes)),
        token_scopes=token_scopes,
        token_workspace_id=token_workspace_id,
    )


@dataclass(frozen=True)
class Action:
    """What a caller wants to do: the level it needs and, for a token, the scope (by default
    `read` for `view` and `write` otherwise, #49). `event` names the audit event of the action,
    so that a refusal is recorded."""

    level: Level
    scope: Scope | None = None
    event: str | None = None

    @property
    def needed_scope(self) -> Scope:
        return self.scope or ("read" if self.level == "view" else "write")


@dataclass(frozen=True)
class Target:
    kind: Literal["workspace", "folder", "object"]
    id: uuid.UUID

    @classmethod
    def workspace(cls, workspace_id: uuid.UUID) -> Target:
        return cls("workspace", workspace_id)

    @classmethod
    def folder(cls, folder_id: uuid.UUID) -> Target:
        return cls("folder", folder_id)

    @classmethod
    def object(cls, object_id: uuid.UUID) -> Target:
        return cls("object", object_id)


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: Literal["not_found", "forbidden"] | None = None


ALLOW: Final = Decision(True)
NOT_FOUND: Final = Decision(False, "not_found")
FORBIDDEN: Final = Decision(False, "forbidden")
