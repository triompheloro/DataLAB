# SPDX-License-Identifier: AGPL-3.0-or-later
"""Documents (resources.md, "Documents"; FR-COLLAB-001, FR-WS-030; #158, decisions 2, 7 and 8).

- `POST /documents`: a catalogue object and an empty document of a kind the core knows
  (`object.created`). The production build knows no kind yet, so it answers 422.
- `GET /documents/{id}/content`: the content of the published version (the default; it needs
  `view`), of the draft (the snapshot and the stored updates, materialised with the core) or of a
  numbered version (both need `edit`). Before the first publication there is no published content:
  404. Versions and publication are in `versions`.
- `POST /documents/{id}/token`: a token for the sync channel, `write` for an editor and `read` for
  anyone who may view. A browser session only; it writes no audit event.
"""

import asyncio
import json
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Final

import datalab_core
from datalab_common.errors import (
    FieldProblem,
    InternalError,
    NotAuthenticatedError,
    NotFoundError,
    PermissionDeniedError,
    ServiceUnavailableError,
    ValidationFailedError,
)
from datalab_common.logs import get_logger
from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncConnection

from datalab_api.audit.schemas import Auth
from datalab_api.auth import service as auth
from datalab_api.authz import service as authz
from datalab_api.catalogue import service as catalogue
from datalab_api.db.tables import OBJECT_TYPES, doc_update, document
from datalab_api.documents import schemas, versions
from datalab_api.documents.signing import Signing

log = get_logger(__name__)
router = APIRouter(prefix="/api/v1/documents", tags=["documents"])
LIFETIME: Final = timedelta(minutes=5)
DRAFT: Final = versions.DRAFT
PUBLISHED: Final = versions.PUBLISHED
# The catalogue object type of a kind: its own name when it is one, and the test-only `scratch`
# is a sheet. A kind with no type here cannot be created.
TYPE_OF_KIND: Final = {"scratch": "sheet"}
VIEW: Final = authz.Action("view")
EDIT: Final = authz.Action("edit")


def object_type_of(kind: str) -> str | None:
    """The object type of `kind`, or None when the core does not know the kind or the catalogue
    has no type for it."""
    if kind not in datalab_core.kinds():
        return None
    found = TYPE_OF_KIND.get(kind, kind)
    return found if found in OBJECT_TYPES else None


async def session_security(context: auth.Context, user: auth.User) -> authz.SecurityContext:
    """The security context of a browser session; a user deactivated since is not authenticated."""
    async with context.database.transaction() as connection:
        found = await authz.context_for(
            connection, user_id=user.session.user_id, auth=Auth.session()
        )
    if found is None:
        raise NotAuthenticatedError()
    return found


Security = Annotated[authz.SecurityContext, Depends(catalogue.security)]
SessionSecurity = Annotated[authz.SecurityContext, Depends(session_security)]


def state_of(kind: str) -> tuple[bytes, int]:
    """The state of an empty document of `kind` and its schema version, from the core."""
    # A client id of its own for the server's first state; browsers choose theirs at random too.
    root = datalab_core.create(kind, secrets.randbits(32))
    content = json.loads(datalab_core.materialise(kind, root, []))
    return root, int(content["schema_version"])


@router.post("", status_code=201, openapi_extra=authz.requires("editor", scope="write"))
async def create_document(
    context: auth.Context,
    who: Security,
    caller: auth.AnyCaller,
    wanted: schemas.DocumentRequest,
    response: Response,
) -> schemas.Document:
    """An empty document of `wanted.kind`, in a folder the caller may edit or at the root of a
    workspace where they are an editor (FR-COLLAB-001)."""
    object_type = object_type_of(wanted.kind)
    if object_type is None:
        raise ValidationFailedError(
            problems=(FieldProblem("/kind", "invalid_value", "invalid_value"),)
        )
    root, version = await asyncio.to_thread(state_of, wanted.kind)
    async with (
        catalogue.refusals_audited(
            context, who, "object.created", wanted.workspace_id, caller.address
        ),
        context.database.transaction() as connection,
    ):
        document_id = await catalogue.create_object(
            connection,
            who,
            workspace_id=wanted.workspace_id,
            folder_id=wanted.folder_id,
            object_type=object_type,
            name=wanted.name,
            clock=context.clock,
            address=caller.address,
        )
        await connection.execute(
            insert(document).values(
                id=document_id,
                workspace_id=wanted.workspace_id,
                kind=wanted.kind,
                schema_version=version,
                snapshot=root,
            )
        )
        level = await authz.level_of(connection, who, authz.Target.object(document_id))
    response.headers["Location"] = f"/api/v1/documents/{document_id}"
    return schemas.Document(
        id=document_id,
        kind=wanted.kind,
        name=wanted.name,
        workspace_id=wanted.workspace_id,
        folder_id=wanted.folder_id,
        my_permission=level or "manage",
    )


@router.get(
    "/{document_id}/content",
    openapi_extra=authz.requires("view (published) / edit (draft, history)", scope="read"),
    responses={
        200: {"description": "The materialised content", "content": {"application/json": {}}}
    },
)
async def read_content(
    context: auth.Context,
    who: Security,
    caller: auth.AnyCaller,
    document_id: uuid.UUID,
    version: Annotated[str | None, Query(max_length=40)] = None,
) -> Response:
    """The content of the published version, of the draft with every update stored so far, or of
    a numbered version. A viewer is served the published content only (FR-COLLAB-010)."""
    version = version or PUBLISHED
    await authz.check(
        context.database,
        who,
        authz.Action("view" if version == PUBLISHED else "edit", scope="read"),
        authz.Target.object(document_id),
        clock=context.clock,
        source_addr=caller.address,
    )
    if version != DRAFT:
        _, content = await versions.content_of(context.database, who, document_id, version)
        return Response(
            content, media_type="application/json", headers={"Cache-Control": "no-store"}
        )
    async with context.database.transaction() as connection:
        await authz.scope(connection, who)
        # The updates first, then the document: a compaction that commits between the two reads
        # has put what it removed into the snapshot read second, and an update seen twice merges
        # to the same state. In the other order those updates would be lost.
        updates = await stored_updates(connection, document_id)
        found = await stored_document(connection, document_id)
        if found is None:
            raise NotFoundError()
        stored = [bytes(update) for seq, update in updates if seq > found.snapshot_seq]
    try:
        body = await asyncio.to_thread(materialised, found.kind, bytes(found.snapshot), stored)
    except datalab_core.DocumentError as error:
        # What the core says is a rule and a node, never a value.
        problem = error.args[0]
        log.error("document.unreadable", "A document cannot be materialised", code=problem.code)
        raise InternalError() from None
    return Response(body, media_type="application/json", headers={"Cache-Control": "no-store"})


async def stored_updates(connection: AsyncConnection, document_id: uuid.UUID) -> list[Any]:
    """The updates stored for a document, in order, with their sequence numbers."""
    rows = await connection.execute(
        select(doc_update.c.seq, doc_update.c.update)
        .where(doc_update.c.document_id == document_id)
        .order_by(doc_update.c.seq)
    )
    return [(row.seq, row.update) for row in rows]


async def stored_document(connection: AsyncConnection, document_id: uuid.UUID) -> Any:
    """The document row, or None."""
    return (await connection.execute(select(document).where(document.c.id == document_id))).first()


def materialised(kind: str, snapshot: bytes, updates: list[bytes]) -> bytes:
    """The content of a stored state and the updates after it."""
    root = datalab_core.merge_updates([snapshot, *updates]) if updates else snapshot
    return datalab_core.materialise(kind, root, [])


@router.post(
    "/{document_id}/token",
    openapi_extra=authz.requires("view (read token) / edit (write token)", scope=None),
)
async def issue_token(
    request: Request,
    context: auth.Context,
    who: SessionSecurity,
    document_id: uuid.UUID,
    wanted: schemas.DocumentTokenRequest,
) -> schemas.DocumentToken:
    """A document token for the sync service: `write` needs `edit`, `read` needs `view`."""
    signing: Signing = request.app.state.signing
    if signing.keys is None or signing.issuer is None:
        raise ServiceUnavailableError()
    async with context.database.transaction() as connection:
        decision = await authz.decide(
            connection,
            who,
            EDIT if wanted.access == "write" else VIEW,
            authz.Target.object(document_id),
        )
        if not decision.allowed:
            raise NotFoundError() if decision.reason == "not_found" else PermissionDeniedError()
        kind = (
            await connection.execute(select(document.c.kind).where(document.c.id == document_id))
        ).scalar()
    if kind is None:
        raise NotFoundError()
    now = context.clock.now()
    token = auth.signed.issue(
        signing.keys,
        issuer=signing.issuer,
        audience="sync",
        subject=str(who.user_id),
        lifetime=LIFETIME,
        now=now,
        bindings={"doc": str(document_id), "access": wanted.access, "kind": kind},
    )
    expires = datetime.fromtimestamp(int(now.timestamp()), UTC) + LIFETIME
    return schemas.DocumentToken(token=token, expires_at=expires, access=wanted.access)
