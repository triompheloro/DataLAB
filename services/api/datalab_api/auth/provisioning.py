# SPDX-License-Identifier: AGPL-3.0-or-later
"""The DataLab user of a checked identity (FR-WS-006, FR-WS-024; ADR-0013).

The user is found by the token's subject, never by email (an email can change at the identity
server). A first sign-in creates the `USER` row and the personal workspace; each sign-in updates
the email, the name, the platform flag, and membership of the federated groups named by the
groups claim. Local groups are DataLab's own and never touched here. The caller records the
returned audit entries, last, in the same transaction.
"""

import uuid
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.dialects.postgresql import insert as upsert
from sqlalchemy.ext.asyncio import AsyncConnection

from datalab_api.audit.schemas import Actor, Auth, Entry
from datalab_api.auth.oidc import Identity, SignInError
from datalab_api.authz import service as authz
from datalab_api.db.tables import group, group_member, user


@dataclass
class Provisioned:
    user_id: uuid.UUID
    created: bool
    entries: list[Entry] = field(default_factory=list)


async def provision(
    connection: AsyncConnection,
    identity: Identity,
    *,
    origin: str,
    now: datetime,
    address: str | None,
) -> Provisioned:
    """The user of `identity`, created or brought up to date; SignInError when it may not sign
    in (deactivated, or its email belongs to another user)."""
    found = (
        await connection.execute(
            select(user.c.id, user.c.status, user.c.is_platform_admin).where(
                user.c.subject == identity.subject
            )
        )
    ).first()
    clash = (
        await connection.execute(
            select(user.c.id).where(
                func.lower(user.c.email) == identity.email.lower(),
                user.c.subject != identity.subject,
            )
        )
    ).first()
    if clash is not None:
        raise SignInError("email_conflict")
    if found is None:
        result = await _create(connection, identity, origin=origin, now=now, address=address)
    else:
        if found.status != "active":
            raise SignInError("deactivated")
        result = Provisioned(found.id, created=False)
        await connection.execute(
            update(user)
            .where(user.c.id == found.id)
            .values(
                email=identity.email,
                display_name=identity.name,
                is_platform_admin=identity.platform_admin,
                last_sign_in=now,
            )
        )
        if found.is_platform_admin != identity.platform_admin:
            result.entries.append(
                _entry(
                    "user.platform_admin_changed",
                    found.id,
                    address,
                    {"user_id": found.id, "enabled": identity.platform_admin},
                )
            )
    result.entries += await _sync_groups(connection, result.user_id, identity.groups, address)
    return result


def _entry(
    event: str, user_id: uuid.UUID, address: str | None, details: dict[str, object], **more: object
) -> Entry:
    return Entry(
        event=event,
        actor=Actor.user(user_id),
        auth=Auth.session(),
        details=details,
        source_addr=address,
        **more,  # type: ignore[arg-type]  # the entry's optional fields, by name
    )


async def _create(
    connection: AsyncConnection,
    identity: Identity,
    *,
    origin: str,
    now: datetime,
    address: str | None,
) -> Provisioned:
    user_id = uuid.uuid7()
    await connection.execute(
        insert(user).values(
            id=user_id,
            email=identity.email,
            display_name=identity.name,
            subject=identity.subject,
            origin=origin,
            is_platform_admin=identity.platform_admin,
            last_sign_in=now,
        )
    )
    # The personal workspace comes with the account (FR-WS-024).
    workspace_id = await authz.create_personal_workspace(connection, user_id, identity.name)
    entries = [
        _entry("user.created", user_id, address, {"user_id": user_id, "origin": origin}),
        _entry(
            "workspace.created",
            user_id,
            address,
            {"is_personal": True},
            workspace_id=workspace_id,
            object_type="workspace",
            object_id=workspace_id,
        ),
    ]
    return Provisioned(user_id, created=True, entries=entries)


async def _sync_groups(
    connection: AsyncConnection, user_id: uuid.UUID, names: tuple[str, ...], address: str | None
) -> list[Entry]:
    """Membership of the federated groups is what the claim says; local groups are untouched."""
    entries = []
    wanted: dict[uuid.UUID, str] = {}
    for name in names:
        created = (
            await connection.execute(
                upsert(group)
                .values(id=uuid.uuid7(), name=name, origin="federated")
                .on_conflict_do_nothing(constraint="uq_group_origin_name")
                .returning(group.c.id)
            )
        ).first()
        if created is not None:
            entries.append(
                _entry(
                    "group.created",
                    user_id,
                    address,
                    {"group_id": created.id, "origin": "federated"},
                )
            )
        group_id = (
            await connection.execute(
                select(group.c.id).where(group.c.origin == "federated", group.c.name == name)
            )
        ).scalar_one()
        wanted[group_id] = name
    current = set(
        (
            await connection.execute(
                select(group_member.c.group_id)
                .join(group, group.c.id == group_member.c.group_id)
                .where(group_member.c.user_id == user_id, group.c.origin == "federated")
            )
        ).scalars()
    )
    for group_id in sorted(set(wanted) - current):
        await connection.execute(insert(group_member).values(group_id=group_id, user_id=user_id))
        entries.append(
            _entry(
                "group.member_added", user_id, address, {"group_id": group_id, "user_id": user_id}
            )
        )
    for group_id in sorted(current - set(wanted)):
        await connection.execute(
            delete(group_member).where(
                group_member.c.group_id == group_id, group_member.c.user_id == user_id
            )
        )
        entries.append(
            _entry(
                "group.member_removed", user_id, address, {"group_id": group_id, "user_id": user_id}
            )
        )
    return entries
