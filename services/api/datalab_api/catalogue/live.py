# SPDX-License-Identifier: AGPL-3.0-or-later
"""The catalogue's server events (WP-M1-27; realtime.md, "Server events" and "Delivery (#86)").

`object.changed` goes to the watchers of the place of the change, checked there: a change at the
root of a workspace is for the watchers of the workspace (realtime.md, "Watching"), one in a
folder for the watchers of that folder. `permission.changed` goes to the users whose access may
have changed. Events are built inside the transaction and published once it has committed: a
refused or rolled-back change publishes nothing.
"""

import uuid
from collections.abc import Iterable, Mapping
from typing import Literal, cast

from datalab_common import events
from datalab_common.events import Audience, CheckKind, Event
from fastapi import Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncConnection

from datalab_api.db.tables import group_member

Change = Literal["renamed", "moved", "deleted", "restored"]


def _place(
    workspace_id: uuid.UUID, folder_id: uuid.UUID | None
) -> tuple[frozenset[uuid.UUID], CheckKind, uuid.UUID]:
    """Who watches a place, and the target checked for it."""
    if folder_id is None:
        return frozenset({workspace_id}), "workspace", workspace_id
    return frozenset({folder_id}), "folder", folder_id


def changed(
    change: Change,
    kind: Literal["object", "folder"],
    item_id: uuid.UUID,
    workspace_id: uuid.UUID,
    folder_id: uuid.UUID | None,
    previous_folder_id: uuid.UUID | None = None,
) -> Event:
    """`object.changed` for an object or a folder now in `folder_id` (its parent, for a
    folder; for a deletion, where it was), following "The check follows the place of the
    change"."""
    here, place_kind, place_id = _place(workspace_id, folder_id)
    audiences: tuple[Audience, ...]
    if change == "deleted":
        audiences = (Audience.watchers(here | {item_id}, place_kind, place_id),)
    elif change == "moved":
        old, old_kind, old_id = _place(workspace_id, previous_folder_id)
        audiences = (
            Audience.watchers(old, old_kind, old_id),
            Audience.watchers(here | {item_id}, kind, item_id),
        )
    else:
        audiences = (Audience.watchers(here | {item_id}, kind, item_id),)
    return Event("object.changed", {"object_id": item_id, "change": change}, audiences)


def metadata_changes(
    kind: Literal["object", "folder"],
    item_id: uuid.UUID,
    workspace_id: uuid.UUID,
    folder_id: uuid.UUID | None,
    values: Mapping[str, object],
    place_field: str,
) -> list[Event]:
    """The events of a change of name or place: `values` are the columns that change, the place
    under `place_field` (`folder_id` of an object, `parent_id` of a folder)."""
    moved = place_field in values
    place = cast("uuid.UUID | None", values[place_field]) if moved else folder_id
    found: list[Event] = []
    if "name" in values:
        found.append(changed("renamed", kind, item_id, workspace_id, place))
    if moved:
        found.append(changed("moved", kind, item_id, workspace_id, place, folder_id))
    return found


async def users_of(
    connection: AsyncConnection, principals: Iterable[tuple[uuid.UUID, str]]
) -> set[uuid.UUID]:
    """The users behind some principals: users themselves, and the members of groups."""
    found: set[uuid.UUID] = set()
    groups: set[uuid.UUID] = set()
    for principal_id, principal_type in principals:
        (groups if principal_type == "group" else found).add(principal_id)
    if groups:
        found |= set(
            (
                await connection.execute(
                    select(group_member.c.user_id).where(group_member.c.group_id.in_(groups))
                )
            ).scalars()
        )
    return found


def permission_changed(target_id: uuid.UUID, users: set[uuid.UUID]) -> Event | None:
    """`permission.changed` about `target_id` for the users whose access may have changed."""
    if not users:
        return None
    return Event("permission.changed", {"object_id": target_id}, (Audience.of_users(*users),))


async def publish(request: Request, *found: Event | None) -> None:
    """After the transaction: publishing never fails the change (datalab_common.events)."""
    channel = events.channel(request.app)
    for event in found:
        if event is not None:
            await channel.publish(event)
