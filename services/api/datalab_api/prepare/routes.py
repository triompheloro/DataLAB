# SPDX-License-Identifier: AGPL-3.0-or-later
"""Uploads (resources.md, "Connect and prepare"; conventions.md, "Content types"; FR-PREP-001 to
-003, -010; NFR-SEC-009).

- `POST /uploads`: declare a file (name and size); refused above `DL_UPLOAD_MAX_BYTES`. The file
  is sent in parts: `PUT /uploads/{id}/parts/{n}`, then `POST /uploads/{id}/complete`.
- `POST /uploads/{id}/inspect`, `.../parse`: the raw file is read by a parser in a sandbox, never
  here; `inspect` answers what was detected and the first rows, `parse` writes Parquet.
- `POST /uploads/{id}/replace`: a parsed upload takes the place of another as a source when its
  columns have the same names, types and order.

Only the uploader reaches an upload; for anyone else it does not exist. Each part is written
without a database transaction open, and the audit entries are written with the change they
record: `object.created` for the upload, `object.details_changed` (the names of the fields) when
the file is complete, parsed or replaced. A parser sandbox's own `sandbox.started` and
`sandbox.stopped` are written by the sandbox module.
"""

import contextlib
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Any, Final

from datalab_common import layout
from datalab_common.errors import (
    ConflictError,
    FieldProblem,
    MalformedRequestError,
    PayloadTooLargeError,
    UnsupportedMediaTypeError,
    ValidationFailedError,
)
from datalab_common.storage import ObjectNotFoundError
from fastapi import APIRouter, Depends, Path, Request, Response
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from datalab_api.audit import service as audit
from datalab_api.audit.schemas import Actor, Entry
from datalab_api.auth import service as auth
from datalab_api.authz import service as authz
from datalab_api.catalogue import service as catalogue
from datalab_api.db.tables import upload as uploads
from datalab_api.prepare import files, parsing, schemas

router = APIRouter(prefix="/api/v1/uploads", tags=["uploads"])
Security = Annotated[authz.SecurityContext, Depends(catalogue.security)]
CHANGED: Final = "object.details_changed"
OCTET: Final = "application/octet-stream"
Number = Annotated[int, Path(ge=1, le=files.MAX_PARTS)]


async def _load(
    connection: AsyncConnection,
    who: authz.SecurityContext,
    upload_id: uuid.UUID,
    *,
    lock: bool = False,
) -> Any:
    """The upload, for its uploader who may still edit in its workspace; for anyone else it does
    not exist (404)."""
    await authz.scope(connection, who)
    query = select(uploads).where(uploads.c.id == upload_id)
    # `lock`: one change to an upload at a time, across processes, until the transaction ends.
    found = (await connection.execute(query.with_for_update() if lock else query)).first()
    if found is None or found.uploader_id != who.user_id:
        raise catalogue.UnknownError()
    await catalogue.require(connection, who, "edit", authz.Target.workspace(found.workspace_id))
    return found


def _entry(who: authz.SecurityContext, row: Any, fields: list[str], address: str | None) -> Entry:
    return Entry(
        event=CHANGED,
        actor=Actor.user(who.user_id),
        auth=who.auth,
        workspace_id=row.workspace_id,
        object_type="upload",
        object_id=row.id,
        details={"fields": fields},
        source_addr=address,
    )


def _shown(row: Any) -> schemas.Upload:
    return schemas.Upload(
        id=row.id,
        workspace_id=row.workspace_id,
        filename=row.filename,
        size_bytes=row.size_bytes,
        part_bytes=row.part_bytes,
        part_count=files.part_count(row.size_bytes, row.part_bytes),
        state=row.state,
        created_at=row.created_at,
    )


@asynccontextmanager
async def _locked(
    context: auth.Authentication,
    who: authz.SecurityContext,
    upload_id: uuid.UUID,
    address: str | None,
) -> AsyncIterator[tuple[AsyncConnection, Any]]:
    """The upload of the caller, locked for the transaction; a refusal is recorded as a denied
    `object.details_changed`."""
    async with (
        catalogue.refusals_audited(context, who, CHANGED, None, address),
        context.database.transaction() as connection,
    ):
        yield connection, await _load(connection, who, upload_id, lock=True)


@router.post("", status_code=201, openapi_extra=authz.requires("editor", scope="write"))
async def create_upload(
    request: Request,
    context: auth.Context,
    who: Security,
    caller: auth.AnyCaller,
    wanted: schemas.UploadRequest,
    response: Response,
) -> schemas.Upload:
    """Declare a file to upload; the answer says how to send it in parts (`part_bytes`)."""
    limit: int = request.app.state.upload_max_bytes
    async with (
        catalogue.refusals_audited(
            context, who, "object.created", wanted.workspace_id, caller.address
        ),
        context.database.transaction() as connection,
    ):
        await catalogue.require(
            connection, who, "edit", authz.Target.workspace(wanted.workspace_id)
        )
        if wanted.size_bytes > limit:
            raise PayloadTooLargeError()
        upload_id = uuid.uuid7()
        now = context.clock.now()
        await connection.execute(
            uploads.insert().values(
                id=upload_id,
                workspace_id=wanted.workspace_id,
                uploader_id=who.user_id,
                filename=wanted.filename,
                size_bytes=wanted.size_bytes,
                part_bytes=files.part_size(wanted.size_bytes),
                state="receiving",
                created_at=now,
                updated_at=now,
            )
        )
        await audit.record(
            connection,
            Entry(
                event="object.created",
                actor=Actor.user(who.user_id),
                auth=who.auth,
                workspace_id=wanted.workspace_id,
                object_type="upload",
                object_id=upload_id,
                source_addr=caller.address,
            ),
            clock=context.clock,
        )
        row = (await connection.execute(select(uploads).where(uploads.c.id == upload_id))).one()
    response.headers["Location"] = f"/api/v1/uploads/{upload_id}"
    return _shown(row)


@router.put(
    "/{upload_id}/parts/{number}",
    status_code=204,
    openapi_extra=authz.requires("uploader", scope="write"),
)
async def put_part(
    request: Request,
    context: auth.Context,
    who: Security,
    caller: auth.AnyCaller,
    upload_id: uuid.UUID,
    number: Number,
) -> Response:
    """One part of the file, as `application/octet-stream`, streamed to the storage. Sending a
    part again replaces it: a failed part is sent again, and so is one the client is unsure of."""
    async with _locked(context, who, upload_id, caller.address) as (_, row):
        if request.headers.get("content-type", "").split(";")[0].strip().lower() != OCTET:
            raise UnsupportedMediaTypeError()
        if row.state != "receiving":
            raise ConflictError()
        if number > files.part_count(row.size_bytes, row.part_bytes):
            raise ValidationFailedError(problems=(_problem("/number", "wrong_part_size"),))
        expected = files.expected_part(row.size_bytes, row.part_bytes, number)
        declared = request.headers.get("content-length")
        if declared is None or not declared.isdigit():
            raise MalformedRequestError()
        if int(declared) > expected:
            raise PayloadTooLargeError()
    # No connection and no lock while the part streams in: a slow client holds nothing but itself.
    storage = request.app.state.storage
    await files.receive_part(
        storage, row.workspace_id, upload_id, number, request.stream(), expected
    )
    # The file may have been joined meanwhile: a part that arrived after the join is not kept.
    async with _locked(context, who, upload_id, caller.address) as (_, found):
        if found.state != "receiving":
            with contextlib.suppress(ObjectNotFoundError):
                await storage.delete(layout.upload_part(row.workspace_id, upload_id, number))
            raise ConflictError()
    return Response(status_code=204)


def _problem(path: str, code: str) -> FieldProblem:
    return FieldProblem(path=path, code=code, message_key=code)


@router.post("/{upload_id}/complete", openapi_extra=authz.requires("uploader", scope="write"))
async def complete_upload(
    request: Request,
    context: auth.Context,
    who: Security,
    caller: auth.AnyCaller,
    upload_id: uuid.UUID,
) -> schemas.Upload:
    """Join the parts into the raw file. A part that is missing, or not the size it must be, is a
    409 that lists it, so that a client that lost its place sends only those."""
    storage = request.app.state.storage
    async with _locked(context, who, upload_id, caller.address) as (connection, row):
        if row.state != "receiving":
            return _shown(row)
        if not await storage.exists(layout.upload_original(row.workspace_id, upload_id)):
            missing = await files.missing_parts(
                storage, row.workspace_id, upload_id, row.size_bytes, row.part_bytes
            )
            if missing:
                raise ValidationFailedError(
                    problems=tuple(_problem(f"/parts/{n}", "missing_part") for n in missing[:50])
                )
        await files.join_parts(storage, row.workspace_id, upload_id, row.size_bytes, row.part_bytes)
        await connection.execute(
            update(uploads)
            .where(uploads.c.id == upload_id)
            .values(state="complete", updated_at=context.clock.now())
        )
        await audit.record(
            connection, _entry(who, row, ["state"], caller.address), clock=context.clock
        )
        row = (await connection.execute(select(uploads).where(uploads.c.id == upload_id))).one()
    return _shown(row)


async def _is_source(connection: AsyncConnection, row: Any) -> bool:
    """Whether the upload has replaced another, or been replaced: parsing it again would change the
    columns that were checked when it took its place."""
    if row.replaced_by is not None:
        return True
    found = await connection.execute(
        select(uploads.c.id).where(uploads.c.replaced_by == row.id).limit(1)
    )
    return found.first() is not None


async def _parsed_with(
    request: Request,
    context: auth.Authentication,
    who: authz.SecurityContext,
    upload_id: uuid.UUID,
    mode: str,
    overrides: schemas.Overrides,
) -> tuple[Any, schemas.Report, str]:
    """Run the parser on a complete upload: the upload, its report and the sandbox's identifier,
    whose output folder the caller removes."""
    async with context.database.transaction() as connection:
        row = await _load(connection, who, upload_id)
        if mode == "parse" and await _is_source(connection, row):
            raise ConflictError(problems=(_problem("/state", "source_in_use"),))
    if row.state == "receiving":
        raise ConflictError(problems=(_problem("/state", "not_complete"),))
    report, sandbox = await parsing.run(
        context.database,
        request.app.state.storage,
        request.app.state.parsers,
        user_id=who.user_id,
        workspace_id=row.workspace_id,
        upload_id=upload_id,
        mode=mode,
        overrides=overrides,
    )
    return row, report, sandbox


def _detected(report: schemas.Report) -> dict[str, Any]:
    return dict(report.detected)


@router.post("/{upload_id}/inspect", openapi_extra=authz.requires("uploader", scope="write"))
async def inspect_upload(
    request: Request,
    context: auth.Context,
    who: Security,
    caller: auth.AnyCaller,
    upload_id: uuid.UUID,
    overrides: schemas.Overrides | None = None,
) -> schemas.Inspection:
    """What a parser sandbox finds in the file: its format, encoding, delimiter, quote, header,
    column types and the first rows, with the overrides applied. Nothing is kept."""
    row, report, sandbox = await _parsed_with(
        request, context, who, upload_id, "inspect", overrides or schemas.Overrides()
    )
    await parsing.finish(request.app.state.storage, row.workspace_id, upload_id, sandbox)
    return schemas.Inspection(
        upload_id=upload_id,
        detected=_detected(report),
        columns=report.columns,
        rows=report.rows,
        rows_scanned=report.rows_scanned,
        row_count=report.row_count,
        warnings=report.warnings,
    )


@router.post("/{upload_id}/parse", openapi_extra=authz.requires("uploader", scope="write"))
async def parse_upload(
    request: Request,
    context: auth.Context,
    who: Security,
    caller: auth.AnyCaller,
    upload_id: uuid.UUID,
    overrides: schemas.Overrides | None = None,
) -> schemas.Parsed:
    """Read the file as the overrides say, in a sandbox, and keep the Parquet file it writes as
    the upload's parsed file, in place of an earlier parse (FR-PREP-002). The service only ever
    reads Parquet after this."""
    storage = request.app.state.storage
    async with (
        catalogue.refusals_audited(context, who, CHANGED, None, caller.address),
    ):
        row, report, sandbox = await _parsed_with(
            request, context, who, upload_id, "parse", overrides or schemas.Overrides()
        )
    try:
        size = None
        path = files.output_path(storage, row.workspace_id, upload_id, sandbox, files.PARSED)
        if path is not None:
            size = files.looks_like_parquet(path)
        if size is None or not report.columns or report.row_count is None:
            raise parsing.failed()
        async with context.database.transaction() as connection:
            await authz.scope(connection, who)
            # One parse of an upload publishes at a time.
            current = await _load(connection, who, upload_id, lock=True)
            if await _is_source(connection, current):
                raise ConflictError(problems=(_problem("/state", "source_in_use"),))
            await files.publish_parsed(storage, row.workspace_id, upload_id, sandbox)
            await connection.execute(
                update(uploads)
                .where(uploads.c.id == upload_id)
                .values(
                    state="parsed",
                    columns=[column.model_dump() for column in report.columns],
                    row_count=report.row_count,
                    parsed_bytes=size,
                    updated_at=context.clock.now(),
                )
            )
            await audit.record(
                connection,
                _entry(who, row, ["state", "columns", "row_count"], caller.address),
                clock=context.clock,
            )
    finally:
        await parsing.finish(storage, row.workspace_id, upload_id, sandbox)
    return schemas.Parsed(
        upload_id=upload_id,
        state="parsed",
        detected=_detected(report),
        columns=report.columns,
        rows=report.rows,
        row_count=report.row_count,
        bytes=size,
        warnings=report.warnings,
    )


def differences(old: list[dict[str, str]], new: list[dict[str, str]]) -> list[FieldProblem]:
    """How the columns of a new file differ from those of the file it would replace: what was
    removed, what was added, what changed type, and whether the order changed."""
    before = {column["name"]: column["type"] for column in old}
    after = {column["name"]: column["type"] for column in new}
    found: list[FieldProblem] = []

    def at(name: str) -> str:
        return "/columns/" + name.replace("~", "~0").replace("/", "~1")

    found += [_problem(at(n), "column_removed") for n in before if n not in after]
    found += [_problem(at(n), "column_added") for n in after if n not in before]
    found += [
        _problem(at(n), "column_type_changed")
        for n in before
        if n in after and before[n] != after[n]
    ]
    kept_before = [n for n in before if n in after]
    kept_after = [n for n in after if n in before]
    if not found and kept_before != kept_after:
        found.append(_problem("/columns", "column_order_changed"))
    return found


@router.post("/{upload_id}/replace", openapi_extra=authz.requires("uploader", scope="write"))
async def replace_upload(
    context: auth.Context,
    who: Security,
    caller: auth.AnyCaller,
    upload_id: uuid.UUID,
    wanted: schemas.ReplaceRequest,
) -> schemas.Replaced:
    """This parsed upload takes the place of `replaces` as a source when its columns have the
    same names, types and order (FR-PREP-010); otherwise 422 lists the differences."""
    async with (
        catalogue.refusals_audited(context, who, CHANGED, None, caller.address),
        context.database.transaction() as connection,
    ):
        # Both rows locked, in the order of their identifiers: two replacements at once, or a
        # parse beside one, wait for each other and never deadlock.
        # The scope first: the table is under row-level security, and a row the caller's
        # transaction cannot see is a row it cannot lock.
        await authz.scope(connection, who)
        for first in sorted((upload_id, wanted.replaces)):
            await connection.execute(
                select(uploads.c.id).where(uploads.c.id == first).with_for_update()
            )
        new = await _load(connection, who, upload_id)
        old = await _load(connection, who, wanted.replaces)
        if new.workspace_id != old.workspace_id or new.id == old.id:
            raise catalogue.UnknownError()
        if new.state != "parsed" or old.state != "parsed":
            raise ConflictError(problems=(_problem("/state", "not_parsed"),))
        if old.replaced_by is not None:
            raise ConflictError()
        problems = differences(list(old.columns), list(new.columns))
        if problems:
            raise ValidationFailedError(problems=tuple(problems))
        await connection.execute(
            update(uploads)
            .where(uploads.c.id == old.id)
            .values(replaced_by=new.id, updated_at=context.clock.now())
        )
        await audit.record(
            connection, _entry(who, new, ["source"], caller.address), clock=context.clock
        )
    return schemas.Replaced(source_id=upload_id, replaced_id=wanted.replaces)
