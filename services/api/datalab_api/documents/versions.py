# SPDX-License-Identifier: AGPL-3.0-or-later
"""Versions and publication of documents (resources.md, "Documents"; FR-VER-001 to -003,
FR-COLLAB-010; #172, decision 1).

- `GET /documents/{id}/versions`: the history, newest first, with authors and time.
- `POST /documents/{id}/versions`: a named version of the draft as it is now.
- `GET /documents/{id}/versions/{n}/diff?against=m`: what differs, from `m` to `n`.
- `POST /documents/{id}/validate`: what would block publishing.
- `POST /documents/{id}/publish`: a version of the draft marked published; viewers read it.
- The content at a version (`GET /documents/{id}/content?version=`) is `content_of`.

The sync service cuts the automatic versions (`dl-sync`). The API service reads the draft as the
sync service stores it, in one snapshot of the database (`consistent`): the snapshot, the updates
after it and the versions are one moment, whatever an editor types or the sync service compacts
meanwhile. A version holds exactly the state it covers, never changes, and the draft is left
untouched.
"""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Annotated, Any, Final

import datalab_core
from datalab_common.clock import Clock
from datalab_common.database import Database
from datalab_common.errors import (
    FieldProblem,
    InternalError,
    MalformedRequestError,
    NotFoundError,
    ValidationFailedError,
)
from datalab_common.events import Audience, Event
from datalab_common.logs import get_logger
from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import func, insert, select, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection

from datalab_api.audit import service as audit
from datalab_api.audit.schemas import Actor, Entry
from datalab_api.auth import service as auth
from datalab_api.authz import service as authz
from datalab_api.catalogue import service as catalogue
from datalab_api.db.tables import doc_update, doc_version, document, object_
from datalab_api.documents import commands, hooks, schemas

log = get_logger(__name__)
router = APIRouter(prefix="/api/v1/documents", tags=["documents"])
Security = Annotated[authz.SecurityContext, Depends(catalogue.security)]
READ: Final = authz.Action("edit", scope="read")
WRITE: Final = authz.Action("edit", scope="write")
DRAFT: Final = "draft"
PUBLISHED: Final = "published"
# The statements that lost a race with the sync service (a compaction of the same document, a
# version cut at the same moment) and are made again over a fresh snapshot.
RETRIED: Final = frozenset({"23505", "40001"})
ATTEMPTS: Final = 4


@dataclass(frozen=True)
class Draft:
    """The draft of a document as one moment of the database holds it."""

    kind: str
    workspace_id: uuid.UUID
    object_type: str
    state: bytes
    # The last update the state holds, and the users of the updates since the last version.
    covered_seq: int
    authors: list[uuid.UUID]
    last_number: int


@asynccontextmanager
async def consistent(database: Database, *, chain: bool = False) -> AsyncIterator[AsyncConnection]:
    """A transaction that sees one moment of the database from its first statement to its last.
    With `chain`, the audit chain is locked before the moment is taken, for a transaction that
    records an entry."""
    async with database.engine.connect() as connection:
        if chain:
            await connection.execution_options(isolation_level="AUTOCOMMIT")
            await audit.hold_chain(connection)
            await connection.commit()
        try:
            await connection.execution_options(isolation_level="REPEATABLE READ")
            async with connection.begin():
                yield connection
        finally:
            if chain:
                try:
                    await connection.execution_options(isolation_level="AUTOCOMMIT")
                    await audit.release_chain(connection)
                    await connection.commit()
                except Exception:  # a session lock must never stay on a pooled connection
                    await connection.invalidate()
                    raise


def retryable(error: DBAPIError) -> bool:
    """Whether the statement lost a race that a new attempt wins."""
    origin = error.orig
    code = getattr(origin, "sqlstate", None) or getattr(
        getattr(origin, "__cause__", None), "sqlstate", None
    )
    return code in RETRIED


def content_bytes(kind: str, state: bytes) -> bytes:
    """The materialised content of a state, exactly as the core gives it."""
    try:
        return datalab_core.materialise(kind, state, [])
    except datalab_core.DocumentError as error:
        # What the core says is a rule and a node, never a value.
        problem = error.args[0]
        log.error("document.unreadable", "A document cannot be materialised", code=problem.code)
        raise InternalError() from None


async def read_draft(connection: AsyncConnection, document_id: uuid.UUID) -> Draft:
    """The draft: what the sync service stored, as of this transaction's snapshot. The caller has
    scoped the transaction."""
    found = (
        await connection.execute(
            select(
                document.c.kind,
                document.c.workspace_id,
                document.c.snapshot,
                document.c.snapshot_seq,
                object_.c.type,
            )
            .join(object_, object_.c.id == document.c.id)
            .where(document.c.id == document_id)
        )
    ).first()
    if found is None:
        raise NotFoundError()
    rows = (
        await connection.execute(
            select(doc_update.c.seq, doc_update.c.update, doc_update.c.user_id)
            .where(doc_update.c.document_id == document_id, doc_update.c.seq > found.snapshot_seq)
            .order_by(doc_update.c.seq)
        )
    ).all()
    previous = (
        await connection.execute(
            select(
                func.coalesce(func.max(doc_version.c.covered_seq), 0),
                func.coalesce(func.max(doc_version.c.number), 0),
            ).where(doc_version.c.document_id == document_id)
        )
    ).one()
    snapshot = bytes(found.snapshot)
    updates = [bytes(row.update) for row in rows]
    state = datalab_core.merge_updates([snapshot, *updates]) if updates else snapshot
    return Draft(
        kind=found.kind,
        workspace_id=found.workspace_id,
        object_type=found.type,
        state=state,
        covered_seq=rows[-1].seq if rows else found.snapshot_seq,
        authors=sorted({row.user_id for row in rows if row.seq > previous[0] and row.user_id}),
        last_number=previous[1],
    )


async def content_of(
    database: Database, who: authz.SecurityContext, document_id: uuid.UUID, version: str
) -> tuple[str, bytes]:
    """The kind of a document and its content at `version`: `draft`, `published` or a number. A
    version that does not exist, or that is not published yet, is not found."""
    async with consistent(database) as connection:
        await authz.scope(connection, who)
        if version == DRAFT:
            draft = await read_draft(connection, document_id)
            kind, state = draft.kind, draft.state
        else:
            if version == PUBLISHED:
                choice = doc_version.c.id == document.c.published_version_id
            elif version.isascii() and version.isdecimal() and len(version) <= 9:
                choice = doc_version.c.number == int(version)
            else:
                raise NotFoundError()
            found = (
                await connection.execute(
                    select(document.c.kind, doc_version.c.materialised)
                    .join(doc_version, doc_version.c.document_id == document.c.id)
                    .where(document.c.id == document_id, choice)
                )
            ).first()
            if found is None:
                raise NotFoundError()
            # A version's content is served as it was stored: byte for byte what the core gave.
            return found.kind, bytes(found.materialised)
    return kind, await asyncio.to_thread(content_bytes, kind, state)


def listed(row: Any) -> schemas.Version:
    return schemas.Version(
        number=row.number,
        kind=row.kind,
        name=row.name,
        is_published=row.is_published,
        authors=list(row.authors),
        at=row.at,
    )


@router.get(
    "/{document_id}/versions",
    openapi_extra=authz.requires("edit", scope="read"),
)
async def list_versions(
    context: auth.Context,
    who: Security,
    caller: auth.AnyCaller,
    document_id: uuid.UUID,
    limit: catalogue.Limit = catalogue.DEFAULT_LIMIT,
    cursor: catalogue.Cursor = None,
) -> schemas.VersionPage:
    """The history of a document, newest first (FR-VER-001)."""
    after = catalogue.decode_cursor(cursor)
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
        published = (
            await connection.execute(
                select(doc_version.c.number)
                .join(document, document.c.published_version_id == doc_version.c.id)
                .where(document.c.id == document_id)
            )
        ).scalar()
        known = (
            await connection.execute(select(document.c.id).where(document.c.id == document_id))
        ).first()
        if known is None:
            raise NotFoundError()
        query = select(doc_version).where(doc_version.c.document_id == document_id)
        if after is not None:
            below = (
                await connection.execute(
                    select(doc_version.c.number).where(
                        doc_version.c.id == after, doc_version.c.document_id == document_id
                    )
                )
            ).scalar()
            if below is None:  # a cursor this document did not give
                raise MalformedRequestError(
                    problems=(FieldProblem("/cursor", "invalid_value", "invalid_value"),)
                )
            query = query.where(doc_version.c.number < below)
        rows = (
            await connection.execute(query.order_by(doc_version.c.number.desc()).limit(limit + 1))
        ).all()
    page = rows[:limit]
    return schemas.VersionPage(
        items=[listed(row) for row in page],
        published_number=published,
        next_cursor=catalogue.encode_cursor(page[-1].id) if len(rows) > limit else None,
    )


@router.get(
    "/{document_id}/versions/{number}/diff",
    openapi_extra=authz.requires("edit", scope="read"),
)
async def compare_versions(
    context: auth.Context,
    who: Security,
    caller: auth.AnyCaller,
    document_id: uuid.UUID,
    number: int,
    against: Annotated[str, Query(max_length=40)],
) -> schemas.Comparison:
    """What differs from `against` (a number, `draft` or `published`) to version `number`
    (FR-VER-002)."""
    await authz.check(
        context.database,
        who,
        READ,
        authz.Target.object(document_id),
        clock=context.clock,
        source_addr=caller.address,
    )
    kind, newer = await content_of(context.database, who, document_id, str(number))
    _, older = await content_of(context.database, who, document_id, against)
    try:
        changes = json.loads(await asyncio.to_thread(datalab_core.diff, kind, older, newer))
    except datalab_core.DocumentError as error:
        problem = error.args[0]
        log.error("document.not_comparable", "Two versions cannot be compared", code=problem.code)
        raise InternalError() from None
    return schemas.Comparison(changes=[schemas.Change(**change) for change in changes])


@router.post(
    "/{document_id}/validate",
    openapi_extra=authz.requires("edit", scope="write"),
)
async def validate_document(
    context: auth.Context,
    who: Security,
    caller: auth.AnyCaller,
    document_id: uuid.UUID,
) -> schemas.Validation:
    """What would block publishing the draft as it is now: nothing when it can be published."""
    await authz.check(
        context.database,
        who,
        WRITE,
        authz.Target.object(document_id),
        clock=context.clock,
        source_addr=caller.address,
    )
    kind, content = await content_of(context.database, who, document_id, DRAFT)
    return schemas.Validation(
        problems=[
            schemas.Problem(path=problem.path, code=problem.code)
            for problem in hooks.problems_of(kind, content)
        ]
    )


async def write_version(
    connection: AsyncConnection,
    who: authz.SecurityContext,
    document_id: uuid.UUID,
    *,
    name: str | None,
    published: bool,
    clock: Clock,
    address: str | None,
) -> tuple[schemas.Version, str]:
    """In the caller's transaction, a `named` version of the draft with its audit entry; for a
    publication, the problems of its kind first, and the document's pointer to it after. Also
    the document's kind."""
    await authz.scope(connection, who)
    await catalogue.require(
        connection, who, "edit", authz.Target.object(document_id), scope="write"
    )
    draft = await read_draft(connection, document_id)
    content = await asyncio.to_thread(content_bytes, draft.kind, draft.state)
    if published:
        problems = hooks.problems_of(draft.kind, content)
        if problems:
            raise ValidationFailedError(problems=tuple(problems))
    now = clock.now()
    row: dict[str, Any] = {
        "id": uuid.uuid7(),
        "document_id": document_id,
        "workspace_id": draft.workspace_id,
        "number": draft.last_number + 1,
        "state": draft.state,
        "materialised": content,
        "covered_seq": draft.covered_seq,
        "authors": draft.authors,
        "kind": "named",
        "name": name,
        "is_published": published,
        "at": now,
    }
    await connection.execute(insert(doc_version).values(**row))
    # The editors connected to the document are told of the version by the sync service.
    await commands.enqueue(
        connection,
        document_id=document_id,
        workspace_id=draft.workspace_id,
        kind="announce",
        version_number=row["number"],
        user_id=who.user_id,
    )
    if published:
        await connection.execute(
            update(document)
            .where(document.c.id == document_id)
            .values(published_version_id=row["id"])
        )
    await audit.record(
        connection,
        Entry(
            event="object.published" if published else "object.details_changed",
            actor=Actor.user(who.user_id),
            auth=who.auth,
            workspace_id=draft.workspace_id,
            object_type=draft.object_type,
            object_id=document_id,
            details={"version": row["number"]} if published else {"fields": ["version_name"]},
            source_addr=address,
        ),
        clock=clock,
    )
    version = schemas.Version(
        number=draft.last_number + 1,
        kind="named",
        name=name,
        is_published=published,
        authors=draft.authors,
        at=now,
    )
    return version, draft.kind


async def written(
    context: auth.Authentication,
    who: authz.SecurityContext,
    address: str | None,
    document_id: uuid.UUID,
    event: str,
    **version: Any,
) -> tuple[schemas.Version, str]:
    """`write_version`, made again over a fresh snapshot when it loses a race with the sync
    service, and recorded as refused when the caller may not."""
    for attempt in range(1, ATTEMPTS + 1):
        try:
            async with (
                catalogue.refusals_audited(context, who, event, None, address),
                consistent(context.database, chain=True) as connection,
            ):
                return await write_version(
                    connection,
                    who,
                    document_id,
                    clock=context.clock,
                    address=address,
                    **version,
                )
        except DBAPIError as error:
            if attempt == ATTEMPTS or not retryable(error):
                raise
    raise AssertionError("unreachable")  # pragma: no cover


@router.post(
    "/{document_id}/versions",
    status_code=201,
    openapi_extra=authz.requires("edit", scope="write"),
)
async def name_version(
    context: auth.Context,
    who: Security,
    caller: auth.AnyCaller,
    document_id: uuid.UUID,
    wanted: schemas.VersionRequest,
) -> schemas.Version:
    """A version, with a name, of the draft as it is now (FR-VER-001)."""
    named, _ = await written(
        context,
        who,
        caller.address,
        document_id,
        "object.details_changed",
        name=wanted.name,
        published=False,
    )
    return named


@router.post(
    "/{document_id}/publish",
    openapi_extra=authz.requires("edit", scope="write"),
    responses={202: {"description": "Published; the kind started a refresh that is not finished"}},
)
async def publish_document(
    request: Request,
    response: Response,
    context: auth.Context,
    who: Security,
    caller: auth.AnyCaller,
    document_id: uuid.UUID,
) -> schemas.Version:
    """Publish the draft as it is now: viewers read this version from now on (FR-VER-003,
    FR-COLLAB-010). Refused with the problems of the kind's validation, if any."""
    version, kind = await written(
        context, who, caller.address, document_id, "object.published", name=None, published=True
    )
    # After the commit: the kind's effect, and the event for the viewers. Neither undoes the
    # publication.
    publisher = hooks.PUBLISHERS.get(kind)
    if publisher is not None:
        try:
            if await publisher(document_id, version.number):
                response.status_code = 202
        except Exception as error:  # the publication stands; the operator reads the log
            log.error("document.publish_hook_failed", "A publish effect failed", error=error)
    await catalogue.publish_events(
        request,
        Event(
            "document.published",
            {"document_id": document_id, "version": version.number},
            (Audience.watchers({document_id}, "object", document_id),),
        ),
    )
    return version
