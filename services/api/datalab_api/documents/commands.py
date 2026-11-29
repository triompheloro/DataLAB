# SPDX-License-Identifier: AGPL-3.0-or-later
"""Restore and discard changes (resources.md, "Documents"; FR-VER-002, FR-VER-003, FR-COLLAB-010;
#172, decisions 2 and 10).

The API service never writes a draft: the sync service is its only writer (#158, decision 13). An
operation here inserts a durable `doc_command`, with its audit entry, in one transaction; the
insert notifies the sync service, which handles the command in the document's single writer and
answers in place. The endpoint answers 202 with the command and its state, and the state is read
again from `GET /documents/{id}/commands/{command_id}`.

- `POST /documents/{id}/versions/{n}/restore`: the draft takes the content of version `n`, as a new
  version; nothing of the history is removed.
- `POST /documents/{id}/discard-changes`: a restore of the published version, resolved here when
  the command is inserted.
- A named version and a publication leave an `announce` command, so that the sync service sends
  the `version` frame of realtime.md to the editors connected to the document.
"""

import uuid
from typing import Annotated, Final

from datalab_common.clock import Clock
from datalab_common.errors import NotFoundError
from fastapi import APIRouter, Depends
from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncConnection

from datalab_api.audit import service as audit
from datalab_api.audit.schemas import Actor, Entry
from datalab_api.auth import service as auth
from datalab_api.authz import service as authz
from datalab_api.catalogue import service as catalogue
from datalab_api.db.tables import doc_command, doc_version, document, object_
from datalab_api.documents import schemas

router = APIRouter(prefix="/api/v1/documents", tags=["documents"])
Security = Annotated[authz.SecurityContext, Depends(catalogue.security)]
READ: Final = authz.Action("edit", scope="read")
EVENT: Final = "object.version_restored"
# Only these commands are asked for through the API; a notice for the editors is not one.
ASKED: Final = ("restore", "discard")
# The widest number a version has (a 32-bit integer in the database).
LAST: Final = 2**31 - 1


async def enqueue(
    connection: AsyncConnection,
    *,
    document_id: uuid.UUID,
    workspace_id: uuid.UUID,
    kind: str,
    version_number: int,
    user_id: uuid.UUID,
) -> uuid.UUID:
    """In the caller's transaction, a command for the sync service. It is notified when the
    transaction commits (a trigger of migration 0013), and never before."""
    command_id = uuid.uuid7()
    await connection.execute(
        insert(doc_command).values(
            id=command_id,
            document_id=document_id,
            workspace_id=workspace_id,
            kind=kind,
            version_number=version_number,
            requested_by=user_id,
        )
    )
    return command_id


async def ask(
    context: auth.Authentication,
    who: authz.SecurityContext,
    address: str | None,
    document_id: uuid.UUID,
    *,
    kind: str,
    number: int | None,
    clock: Clock,
) -> schemas.Command:
    """Insert a `restore` of version `number`, or a `discard` (the published version when
    `number` is None), with its audit entry; a refused caller is recorded as refused."""
    async with (
        catalogue.refusals_audited(context, who, EVENT, None, address),
        context.database.transaction() as connection,
    ):
        await authz.scope(connection, who)
        await catalogue.require(
            connection, who, "edit", authz.Target.object(document_id), scope="write"
        )
        found = (
            await connection.execute(
                select(document.c.workspace_id, object_.c.type)
                .join(object_, object_.c.id == document.c.id)
                .where(document.c.id == document_id)
            )
        ).first()
        if found is None:
            raise NotFoundError()
        if number is None:
            number = (
                await connection.execute(
                    select(doc_version.c.number)
                    .join(document, document.c.published_version_id == doc_version.c.id)
                    .where(document.c.id == document_id)
                )
            ).scalar()
        exists = (
            number is not None
            and 1 <= number <= LAST
            and (
                await connection.execute(
                    select(doc_version.c.number).where(
                        doc_version.c.document_id == document_id, doc_version.c.number == number
                    )
                )
            ).first()
        )
        if not exists or number is None:
            # No such version, or nothing published to return to.
            raise NotFoundError()
        command_id = await enqueue(
            connection,
            document_id=document_id,
            workspace_id=found.workspace_id,
            kind=kind,
            version_number=number,
            user_id=who.user_id,
        )
        await audit.record(
            connection,
            Entry(
                event=EVENT,
                actor=Actor.user(who.user_id),
                auth=who.auth,
                workspace_id=found.workspace_id,
                object_type=found.type,
                object_id=document_id,
                details={"version": number},
                source_addr=address,
            ),
            clock=clock,
        )
    return schemas.Command(id=command_id, kind=kind, state="pending", version=None, reason=None)  # type: ignore[arg-type]


@router.post(
    "/{document_id}/versions/{number}/restore",
    status_code=202,
    openapi_extra=authz.requires("edit", scope="write"),
)
async def restore_version(
    context: auth.Context,
    who: Security,
    caller: auth.AnyCaller,
    document_id: uuid.UUID,
    number: int,
) -> schemas.Command:
    """Give the draft the content of a version, as a new version (FR-VER-002). The sync service
    does it: the answer is the command, to be read again until it is done."""
    return await ask(
        context,
        who,
        caller.address,
        document_id,
        kind="restore",
        number=number,
        clock=context.clock,
    )


@router.post(
    "/{document_id}/discard-changes",
    status_code=202,
    openapi_extra=authz.requires("edit", scope="write"),
)
async def discard_changes(
    context: auth.Context,
    who: Security,
    caller: auth.AnyCaller,
    document_id: uuid.UUID,
) -> schemas.Command:
    """Return the draft to the published version for every connected editor (FR-VER-003,
    FR-COLLAB-010). Before the first publication there is nothing to return to: 404."""
    return await ask(
        context, who, caller.address, document_id, kind="discard", number=None, clock=context.clock
    )


@router.get(
    "/{document_id}/commands/{command_id}",
    openapi_extra=authz.requires("edit", scope="read"),
)
async def read_command(
    context: auth.Context,
    who: Security,
    caller: auth.AnyCaller,
    document_id: uuid.UUID,
    command_id: uuid.UUID,
) -> schemas.Command:
    """The state of a restore or a discard: `pending` until the sync service has handled it, then
    `done` with the number of the version it made, or `failed` with the reason."""
    await authz.check(
        context.database,
        who,
        READ,
        authz.Target.object(document_id),
        clock=context.clock,
        source_addr=caller.address,
    )
    async with context.database.transaction() as connection:
        await authz.scope(connection, who)
        row = (
            await connection.execute(
                select(doc_command).where(
                    doc_command.c.id == command_id,
                    doc_command.c.document_id == document_id,
                    doc_command.c.kind.in_(ASKED),
                )
            )
        ).first()
    if row is None:
        raise NotFoundError()
    return schemas.Command(
        id=row.id,
        kind=row.kind,
        state=row.status,
        version=row.result_version,
        reason=row.reason,
    )
