# SPDX-License-Identifier: AGPL-3.0-or-later
"""Connections to source databases (resources.md, "Connect and prepare"; FR-PREP-004 to -009,
-011; NFR-SEC-022).

- `GET /connector-types`: the connectors the registry found, with their settings schema.
- `POST /connections`, `GET`, `PATCH /connections/{id}`: a connection is an object of the
  catalogue. It is tested before it is kept: a failed test saves nothing. Its user and password are
  sealed by the secrets envelope of the workspace and are never in a response, a log line or an
  audit entry.
- `POST /connections/test`, `POST /connections/{id}/test`: the test, with the driver's own message
  (the credentials removed) when it fails.
- `GET /connections/{id}/schemas`, `/tables?schema=`, `/tables/{name}/columns?schema=`,
  `/tables/{name}/preview?schema=&limit=`: browsing and the first rows.

Using a connection is the capability `connection.use` (`capability.py`), checked here on the server
and separate from seeing the connection and from the datasets built on it. Every connection goes
through the outgoing guard (`outgoing.py`) to the address it allowed, and runs in a worker thread
with a deadline. A refusal is audited as a denied `connection.used`; a use is audited once per user,
connection and five-minute window.
"""

import asyncio
import base64
import datetime
import decimal
import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Any, Final, get_args

from datalab_common import egress, envelope, i18n
from datalab_common.config import SecretValue
from datalab_common.errors import (
    ConflictError,
    FieldProblem,
    NotFoundError,
    ServiceUnavailableError,
    ValidationFailedError,
)
from datalab_query import connectors
from datalab_query.connectors import tls as connector_tls
from datalab_query.connectors.protocol import MAX_ROWS, scrub
from fastapi import APIRouter, Depends, Path, Query, Request, Response
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from datalab_api.audit import service as audit
from datalab_api.audit.schemas import Actor, Entry
from datalab_api.auth import service as auth
from datalab_api.authz import service as authz
from datalab_api.catalogue import service as catalogue
from datalab_api.db import encryption
from datalab_api.db.tables import audit_event, object_
from datalab_api.db.tables import connection as connections
from datalab_api.prepare import capability, outgoing, schemas

router = APIRouter(prefix="/api/v1/connections", tags=["connections"])
types_router = APIRouter(prefix="/api/v1/connector-types", tags=["connections"])
Security = Annotated[authz.SecurityContext, Depends(catalogue.security)]
# The most a call to a source may take, the connector's own timeouts aside (the driver may be stuck
# in a way its timeouts do not reach).
DEADLINE_SECONDS: Final = 45.0
WINDOW_SECONDS: Final = 300
FIELD: Final = "credentials_enc"
USED: Final = "connection.used"
SchemaQuery = Annotated[str, Query(min_length=1, max_length=255)]
RowLimit = Annotated[int, Query(ge=1, le=MAX_ROWS)]
MAX_SAFE_INTEGER: Final = 2**53 - 1


# --- Helpers ---------------------------------------------------------------------------------


def registry(request: Request) -> connectors.Registry:
    """The connectors: those found in their directories, once, unless the application was given
    others."""
    found: connectors.Registry | None = getattr(request.app.state, "connectors", None)
    if found is None:
        found = connectors.discover()
        request.app.state.connectors = found
    return found


def _masters(request: Request) -> envelope.MasterKeys:
    found: envelope.MasterKeys | None = getattr(request.app.state, "masters", None)
    if found is None:
        raise ServiceUnavailableError()
    return found


def _problem(path: str, code: str) -> FieldProblem:
    return FieldProblem(path=path, code=code, message_key=code)


def _connector(request: Request, connection_type: str) -> connectors.Connector:
    found = registry(request).get(connection_type)
    if found is None:
        raise ValidationFailedError(
            problems=(_problem("/connection_type", "unknown_connection_type"),)
        )
    return found


def _language(request: Request) -> str:
    return i18n.negotiate(request.headers.get("accept-language"))


def _tls_of(settings: dict[str, Any]) -> connectors.Tls:
    tls = settings.get("tls", {})
    return connectors.Tls(
        verify=bool(tls.get("verify", True)), ca_certificate=tls.get("ca_certificate")
    )


def _stored(settings: schemas.ConnectionSettings) -> dict[str, Any]:
    """The settings as kept: no field with no value."""
    return settings.model_dump(mode="json", exclude_none=True)


def _shown(row: Any) -> schemas.Connection:
    return schemas.Connection(
        id=row.id,
        workspace_id=row.workspace_id,
        connection_type=row.driver,
        settings=schemas.ConnectionSettings.model_validate(row.settings),
        has_credentials=True,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _certificate_checked(settings: schemas.ConnectionSettings) -> None:
    pem = settings.tls.ca_certificate
    if pem is None:
        return
    try:
        connector_tls.check_certificate(pem)
    except connector_tls.InvalidCertificateError:
        raise ValidationFailedError(
            problems=(_problem("/settings/tls/ca_certificate", "invalid_certificate"),)
        ) from None


async def _seal(
    connection: AsyncConnection,
    request: Request,
    workspace_id: uuid.UUID,
    record_id: uuid.UUID,
    user: str,
    password: str,
) -> bytes:
    sealer = envelope.Envelope(_masters(request), encryption.DatabaseKeys(connection))
    payload = SecretValue(json.dumps({"user": user, "password": password}))
    return await sealer.encrypt(envelope.Scope(workspace_id), FIELD, record_id, payload)


async def _unseal(
    connection: AsyncConnection, request: Request, row: Any
) -> tuple[SecretValue, SecretValue]:
    sealer = envelope.Envelope(_masters(request), encryption.DatabaseKeys(connection))
    opened = await sealer.decrypt(
        envelope.Scope(row.workspace_id), FIELD, row.id, bytes(row.credentials_enc)
    )
    found = json.loads(opened.reveal())
    return SecretValue(found["user"]), SecretValue(found["password"])


async def _fetch(connection: AsyncConnection, connection_id: uuid.UUID) -> Any:
    """The row of a connection, after the caller's right to it was checked."""
    row = (
        await connection.execute(
            select(
                connections.c.id,
                connections.c.workspace_id,
                connections.c.driver,
                connections.c.settings,
                connections.c.credentials_enc,
                object_.c.created_at,
                object_.c.updated_at,
            )
            .join(object_, object_.c.id == connections.c.id)
            .where(connections.c.id == connection_id, object_.c.deleted_at.is_(None))
        )
    ).first()
    if row is None:
        raise catalogue.UnknownError()
    return row


async def _load(
    connection: AsyncConnection,
    who: authz.SecurityContext,
    connection_id: uuid.UUID,
    level: authz.Level = "view",
    scope: authz.Scope = "read",
) -> Any:
    """The connection for a caller who may `level` it; for anyone else it does not exist."""
    await catalogue.require(connection, who, level, authz.Target.object(connection_id), scope=scope)
    return await _fetch(connection, connection_id)


@dataclass(frozen=True)
class Attempt:
    """A call to a source that was made, or could not be: what to tell the caller."""

    outcome: Any = None
    error: connectors.ConnectorError | None = None


async def _target(
    request: Request,
    context: auth.Authentication,
    settings: dict[str, Any],
    user: SecretValue,
    password: SecretValue,
) -> connectors.Target:
    """The target of a connector call: the destination only if the guard allows it
    (`egress.RefusedError` otherwise)."""
    async with context.database.transaction() as database:
        allowed = await outgoing.allow_list(database, request)
    endpoint = await outgoing.checked(
        outgoing.guard(request, allowed), settings["host"], int(settings["port"])
    )
    return connectors.Target(
        settings=connectors.Settings(
            host=settings["host"],
            port=int(settings["port"]),
            database=settings["database"],
            tls=_tls_of(settings),
        ),
        credentials=connectors.Credentials(user, password),
        endpoint=endpoint,
    )


async def _attempt[T](
    request: Request,
    context: auth.Authentication,
    connector: connectors.Connector,
    settings: dict[str, Any],
    user: SecretValue,
    password: SecretValue,
    work: Callable[[connectors.Connector, connectors.Target], T],
) -> T:
    """Run `work` in a worker thread against the source, within the deadline. A failure is a
    ConnectorError whose message holds none of the credentials: `destination_refused` when the
    guard refused, `timeout` when the deadline passed."""
    credentials = connectors.Credentials(user, password)
    language = _language(request)
    try:
        target = await _target(request, context, settings, user, password)
        async with asyncio.timeout(DEADLINE_SECONDS):
            return await asyncio.to_thread(work, connector, target)
    except egress.RefusedError:
        raise connectors.ConnectorError(
            "destination_refused", i18n.message(language, "connection.destination_refused")
        ) from None
    except TimeoutError:
        raise connectors.ConnectorError(
            "timeout", i18n.message(language, "connection.timeout")
        ) from None
    except connectors.ConnectorError as error:
        raise connectors.ConnectorError(error.code, scrub(error.message, credentials)) from None


def _outcome(error: connectors.ConnectorError) -> schemas.ConnectionTest:
    known: tuple[schemas.FailureCode, ...] = get_args(schemas.FailureCode)
    code: schemas.FailureCode = next((c for c in known if c == error.code), "failed")
    return schemas.ConnectionTest(ok=False, code=code, message=error.message)


async def _tested(
    request: Request,
    context: auth.Authentication,
    connector: connectors.Connector,
    settings: dict[str, Any],
    user: SecretValue,
    password: SecretValue,
) -> schemas.ConnectionTest:
    try:
        result = await _attempt(
            request, context, connector, settings, user, password, lambda c, t: c.test(t)
        )
    except connectors.ConnectorError as error:
        return _outcome(error)
    return schemas.ConnectionTest(
        ok=True, latency_ms=result.latency_ms, table_count=result.table_count
    )


def _refuse_untested(outcome: schemas.ConnectionTest) -> None:
    """A connection that failed its test is not saved (FR-PREP-005)."""
    if outcome.ok:
        return
    if outcome.code == "destination_refused":
        path, code = "/settings/host", "destination_refused"
    elif outcome.code in {"unreachable", "timeout"}:
        path, code = "/settings/host", "connection_test_failed"
    elif outcome.code == "tls_failed":
        path, code = "/settings/tls", "connection_test_failed"
    elif outcome.code == "authentication_failed":
        path, code = "/credentials", "connection_test_failed"
    else:
        path, code = "/", "connection_test_failed"
    raise ValidationFailedError(problems=(_problem(path, code),))


async def _may_create(
    database: AsyncConnection,
    who: authz.SecurityContext,
    workspace_id: uuid.UUID,
    folder_id: uuid.UUID | None,
) -> None:
    """Refuse, before any connection is made, a caller who may not put an object there."""
    target = (
        authz.Target.workspace(workspace_id)
        if folder_id is None
        else authz.Target.folder(folder_id)
    )
    await catalogue.require(database, who, "edit", target, scope="write")


def _entry(
    who: authz.SecurityContext,
    event: str,
    workspace_id: uuid.UUID,
    object_id: uuid.UUID,
    driver: str,
    address: str | None,
) -> Entry:
    return Entry(
        event=event,
        actor=Actor.user(who.user_id),
        auth=who.auth,
        workspace_id=workspace_id,
        object_type="connection",
        object_id=object_id,
        details={"connection_type": driver},
        source_addr=address,
    )


# --- Connector types -------------------------------------------------------------------------


@types_router.get("", openapi_extra=authz.requires("signed in", scope="read"))
async def list_connector_types(request: Request, who: Security) -> schemas.ConnectorTypes:
    """The connectors found in their directories (FR-PREP-011), with their settings schema."""
    return schemas.ConnectorTypes(
        items=[
            schemas.ConnectorType(
                id=found.type_id, name=found.display_name, config_schema=found.config_schema()
            )
            for found in registry(request).listed()
        ]
    )


# --- Creating, reading, changing ---------------------------------------------------------------


@router.post(
    "/test", response_model_exclude_none=True, openapi_extra=authz.requires("editor", scope="write")
)
async def test_unsaved(
    request: Request,
    context: auth.Context,
    who: Security,
    caller: auth.AnyCaller,
    wanted: schemas.ConnectionTestRequest,
) -> schemas.ConnectionTest:
    """Test the values of a connection that is not saved (FR-PREP-005); the driver's message when
    it fails, with no credential in it."""
    async with (
        catalogue.refusals_audited(context, who, USED, wanted.workspace_id, caller.address),
        context.database.transaction() as database,
    ):
        await catalogue.require(
            database, who, "edit", authz.Target.workspace(wanted.workspace_id), scope="write"
        )
    connector = _connector(request, wanted.connection_type)
    _certificate_checked(wanted.settings)
    return await _tested(
        request,
        context,
        connector,
        _stored(wanted.settings),
        SecretValue(wanted.credentials.user),
        SecretValue(wanted.credentials.password),
    )


@router.post(
    "",
    status_code=201,
    response_model_exclude_none=True,
    openapi_extra=authz.requires("editor", scope="write"),
)
async def create_connection(
    request: Request,
    context: auth.Context,
    who: Security,
    caller: auth.AnyCaller,
    wanted: schemas.ConnectionRequest,
    response: Response,
) -> schemas.Connection:
    """Create a connection: tested first, saved only if the test succeeds, its credentials sealed
    (FR-PREP-004 to -006). The creation is audited in the transaction that makes it."""
    async with (
        catalogue.refusals_audited(
            context, who, "connection.created", wanted.workspace_id, caller.address
        ),
        context.database.transaction() as database,
    ):
        await _may_create(database, who, wanted.workspace_id, wanted.folder_id)
    connector = _connector(request, wanted.connection_type)
    _certificate_checked(wanted.settings)
    settings = _stored(wanted.settings)
    _refuse_untested(
        await _tested(
            request,
            context,
            connector,
            settings,
            SecretValue(wanted.credentials.user),
            SecretValue(wanted.credentials.password),
        )
    )
    async with (
        catalogue.refusals_audited(
            context, who, "connection.created", wanted.workspace_id, caller.address
        ),
        context.database.transaction() as database,
    ):
        await authz.scope(database, who)
        connection_id = await catalogue.create_object(
            database,
            who,
            workspace_id=wanted.workspace_id,
            folder_id=wanted.folder_id,
            object_type="connection",
            name=wanted.name,
            description=wanted.description,
            clock=context.clock,
            address=caller.address,
        )
        sealed = await _seal(
            database,
            request,
            wanted.workspace_id,
            connection_id,
            wanted.credentials.user,
            wanted.credentials.password,
        )
        await database.execute(
            connections.insert().values(
                id=connection_id,
                workspace_id=wanted.workspace_id,
                driver=wanted.connection_type,
                settings=settings,
                credentials_enc=sealed,
            )
        )
        events = ["connection.created"]
        if not wanted.settings.tls.verify:
            events.append("connection.tls_verification_disabled")
        for event in events:
            await audit.record(
                database,
                _entry(
                    who,
                    event,
                    wanted.workspace_id,
                    connection_id,
                    wanted.connection_type,
                    caller.address,
                ),
                clock=context.clock,
            )
        row = await _fetch(database, connection_id)
    response.headers["Location"] = f"/api/v1/connections/{connection_id}"
    return _shown(row)


@router.get(
    "/{connection_id}",
    response_model_exclude_none=True,
    openapi_extra=authz.requires("view", scope="read"),
)
async def get_connection(
    context: auth.Context, who: Security, connection_id: uuid.UUID
) -> schemas.Connection:
    """The connection, with no credential (FR-PREP-006)."""
    async with context.database.transaction() as database:
        row = await _load(database, who, connection_id)
    return _shown(row)


@router.patch(
    "/{connection_id}",
    response_model_exclude_none=True,
    openapi_extra=authz.requires("edit", scope="write"),
)
async def change_connection(
    request: Request,
    context: auth.Context,
    who: Security,
    caller: auth.AnyCaller,
    connection_id: uuid.UUID,
    wanted: schemas.ConnectionChange,
) -> schemas.Connection:
    """New settings and/or credentials, tested before they replace the stored ones. A new user or
    password alone keeps the other."""
    if wanted.settings is None and (
        wanted.credentials is None
        or (wanted.credentials.user is None and wanted.credentials.password is None)
    ):
        raise ValidationFailedError(problems=(_problem("/", "invalid_value"),))
    async with (
        catalogue.refusals_audited(context, who, "connection.changed", None, caller.address),
        context.database.transaction() as database,
    ):
        row = await _load(database, who, connection_id, "edit", "write")
        user, password = await _unseal(database, request, row)
    connector = _connector(request, row.driver)
    if wanted.settings is not None:
        _certificate_checked(wanted.settings)
    settings = _stored(wanted.settings) if wanted.settings is not None else dict(row.settings)
    # Another destination or another TLS choice does not get the stored credentials sent to it:
    # the user and the password are given again (a connection cannot be pointed at a host that
    # learns them).
    if settings != dict(row.settings) and not (
        wanted.credentials is not None and wanted.credentials.user and wanted.credentials.password
    ):
        raise ValidationFailedError(problems=(_problem("/credentials", "credentials_required"),))
    if wanted.credentials is not None:
        user = SecretValue(wanted.credentials.user) if wanted.credentials.user else user
        password = (
            SecretValue(wanted.credentials.password) if wanted.credentials.password else password
        )
    _refuse_untested(await _tested(request, context, connector, settings, user, password))
    was_verified = _tls_of(dict(row.settings)).verify
    async with (
        catalogue.refusals_audited(context, who, "connection.changed", None, caller.address),
        context.database.transaction() as database,
    ):
        # The lock first (under the caller's scope), then what is read and compared.
        await authz.scope(database, who)
        locked = (
            await database.execute(
                select(connections.c.id).where(connections.c.id == connection_id).with_for_update()
            )
        ).first()
        current = await _load(database, who, connection_id, "edit", "write")
        if (
            locked is None
            or current.settings != row.settings
            or bytes(current.credentials_enc) != bytes(row.credentials_enc)
        ):
            raise ConflictError()
        sealed = await _seal(
            database, request, row.workspace_id, connection_id, user.reveal(), password.reveal()
        )
        await database.execute(
            update(connections)
            .where(connections.c.id == connection_id)
            .values(settings=settings, credentials_enc=sealed)
        )
        await database.execute(
            update(object_)
            .where(object_.c.id == connection_id)
            .values(updated_at=context.clock.now(), version=object_.c.version + 1)
        )
        events = ["connection.changed"]
        if was_verified and not _tls_of(settings).verify:
            events.append("connection.tls_verification_disabled")
        for event in events:
            await audit.record(
                database,
                _entry(who, event, row.workspace_id, connection_id, row.driver, caller.address),
                clock=context.clock,
            )
        changed = await _fetch(database, connection_id)
    return _shown(changed)


# --- Using a connection ------------------------------------------------------------------------


@dataclass(frozen=True)
class Use:
    row: Any
    connector: connectors.Connector
    user: SecretValue
    password: SecretValue

    @property
    def settings(self) -> dict[str, Any]:
        return dict(self.row.settings)


async def _denied(
    context: auth.Authentication,
    who: authz.SecurityContext,
    caller: auth.Caller,
    row: Any,
) -> None:
    """Record a refusal: the connection's identifier and workspace only to a caller who may know
    it (a refusal, not a "not found")."""
    await audit.record_refused(
        context.database,
        Entry(
            event=USED,
            actor=Actor.user(who.user_id),
            auth=who.auth,
            outcome="denied",
            workspace_id=row.workspace_id if row is not None else None,
            object_type="connection" if row is not None else None,
            object_id=row.id if row is not None else None,
            source_addr=caller.address,
        ),
    )


async def _admitted(
    request: Request,
    context: auth.Authentication,
    who: authz.SecurityContext,
    caller: auth.Caller,
    connection_id: uuid.UUID,
) -> Use:
    """The connection for a caller who may see it and has `connection.use`; a refusal is audited."""
    row: Any = None
    try:
        async with context.database.transaction() as database:
            row = await _load(database, who, connection_id)
            if not await capability.may_use(database, who, row.workspace_id, row.id):
                raise catalogue.RefusedError()
            user, password = await _unseal(database, request, row)
    except catalogue.RefusedError, catalogue.UnknownError:
        await _denied(context, who, caller, row)
        raise
    connector = registry(request).get(row.driver)
    if connector is None:
        raise ConflictError()
    return Use(row, connector, user, password)


async def _recorded(
    context: auth.Authentication,
    who: authz.SecurityContext,
    caller: auth.Caller,
    use: Use,
    rows: int,
) -> None:
    """`connection.used`, once per user, connection and window, in one transaction with the check
    that it is not yet there (audit.md, "Event catalogue")."""
    now = int(context.clock.now().timestamp())
    start = now - now % WINDOW_SECONDS
    async with context.database.transaction() as database:
        seen = (
            await database.execute(
                select(audit_event.c.seq)
                .where(
                    audit_event.c.event == USED,
                    audit_event.c.actor_id == who.user_id,
                    audit_event.c.object_id == use.row.id,
                    audit_event.c.outcome == "success",
                    audit_event.c.details["window_start"].astext == str(start),
                )
                .limit(1)
            )
        ).first()
        if seen is None:
            await audit.record(
                database,
                Entry(
                    event=USED,
                    actor=Actor.user(who.user_id),
                    auth=who.auth,
                    workspace_id=use.row.workspace_id,
                    object_type="connection",
                    object_id=use.row.id,
                    details={"window_start": start, "query_count": 1, "row_count": rows},
                    source_addr=caller.address,
                ),
                clock=context.clock,
            )


async def _used[T](
    request: Request,
    context: auth.Authentication,
    who: authz.SecurityContext,
    caller: auth.Caller,
    connection_id: uuid.UUID,
    work: Callable[[connectors.Connector, connectors.Target], T],
    rows: Callable[[T], int] = lambda _: 0,
) -> T:
    """Run `work` against the source as a use of the connection. A source that cannot be reached
    is a 503, a table it does not have is a 404, a destination the guard now refuses is a 422."""
    use = await _admitted(request, context, who, caller, connection_id)
    try:
        found = await _attempt(
            request, context, use.connector, use.settings, use.user, use.password, work
        )
    except connectors.ConnectorError as error:
        await _recorded(context, who, caller, use, 0)
        if error.code == "unknown_table":
            raise NotFoundError() from None
        if error.code == "destination_refused":
            raise ValidationFailedError(
                problems=(_problem("/settings/host", "destination_refused"),)
            ) from None
        raise ServiceUnavailableError() from None
    await _recorded(context, who, caller, use, rows(found))
    return found


@router.post(
    "/{connection_id}/test",
    response_model_exclude_none=True,
    openapi_extra=authz.requires("connection.use", scope="read"),
)
async def test_saved(
    request: Request,
    context: auth.Context,
    who: Security,
    caller: auth.AnyCaller,
    connection_id: uuid.UUID,
) -> schemas.ConnectionTest:
    """Test a saved connection with its stored credentials (FR-PREP-005)."""
    use = await _admitted(request, context, who, caller, connection_id)
    outcome = await _tested(request, context, use.connector, use.settings, use.user, use.password)
    await _recorded(context, who, caller, use, 0)
    return outcome


@router.get(
    "/{connection_id}/schemas", openapi_extra=authz.requires("connection.use", scope="read")
)
async def list_schemas(
    request: Request,
    context: auth.Context,
    who: Security,
    caller: auth.AnyCaller,
    connection_id: uuid.UUID,
) -> schemas.SchemaNames:
    """The schemas of the source (FR-PREP-007)."""
    found = await _used(request, context, who, caller, connection_id, lambda c, t: c.describe(t))
    return schemas.SchemaNames(
        items=[schemas.SchemaName(name=name) for name in found.schemas or ()]
    )


@router.get("/{connection_id}/tables", openapi_extra=authz.requires("connection.use", scope="read"))
async def list_tables(
    request: Request,
    context: auth.Context,
    who: Security,
    caller: auth.AnyCaller,
    connection_id: uuid.UUID,
    schema: SchemaQuery,
) -> schemas.TableEntries:
    """The tables and views of a schema."""
    found = await _used(
        request, context, who, caller, connection_id, lambda c, t: c.describe(t, schema=schema)
    )
    return schemas.TableEntries(
        items=[schemas.TableEntry(name=item.name, kind=item.kind) for item in found.tables or ()]
    )


@router.get(
    "/{connection_id}/tables/{name}/columns",
    openapi_extra=authz.requires("connection.use", scope="read"),
)
async def list_columns(
    request: Request,
    context: auth.Context,
    who: Security,
    caller: auth.AnyCaller,
    connection_id: uuid.UUID,
    name: Annotated[str, Path(min_length=1, max_length=255)],
    schema: SchemaQuery,
) -> schemas.ColumnEntries:
    """The columns of a table or view, with their types."""
    found = await _used(
        request,
        context,
        who,
        caller,
        connection_id,
        lambda c, t: c.describe(t, schema=schema, table=name),
    )
    return schemas.ColumnEntries(
        items=[
            schemas.ColumnEntry(
                name=item.name, type=item.type, nullable=item.nullable, position=item.position
            )
            for item in found.columns or ()
        ]
    )


def cell(value: Any) -> Any:
    """A value of a row as JSON, exactly: a decimal, an integer past 2^53, a float that JSON cannot
    write, a date or a time is its text; bytes are base64."""
    if value is None or isinstance(value, bool | str):
        return value
    if isinstance(value, int):
        return value if abs(value) <= MAX_SAFE_INTEGER else str(value)
    if isinstance(value, float):
        return value if value == value and abs(value) != float("inf") else str(value)
    if isinstance(value, decimal.Decimal):
        return str(value)
    if isinstance(value, datetime.date | datetime.time):
        return value.isoformat()
    if isinstance(value, bytes | bytearray):
        return base64.b64encode(bytes(value)).decode("ascii")
    return str(value)


@router.get(
    "/{connection_id}/tables/{name}/preview",
    openapi_extra=authz.requires("connection.use", scope="read"),
)
async def preview_table(
    request: Request,
    context: auth.Context,
    who: Security,
    caller: auth.AnyCaller,
    connection_id: uuid.UUID,
    name: Annotated[str, Path(min_length=1, max_length=255)],
    schema: SchemaQuery,
    limit: RowLimit = 100,
) -> schemas.Preview:
    """The first rows of a table or view, at most `limit` (1000)."""

    def read(connector: connectors.Connector, target: connectors.Target) -> Any:
        return list(connector.read(target, connectors.TableRef(schema, name), (), limit))

    batches = await _used(
        request,
        context,
        who,
        caller,
        connection_id,
        read,
        lambda found: sum(batch.num_rows for batch in found),
    )
    rows: list[list[Any]] = []
    columns: list[schemas.PreviewColumn] = []
    for batch in batches:
        if not columns:
            columns = [
                schemas.PreviewColumn(name=field.name, type=str(field.type))
                for field in batch.schema
            ]
        rows += [[cell(item) for item in row.values()] for row in batch.to_pylist()]
    return schemas.Preview(columns=columns, rows=rows[:limit])
