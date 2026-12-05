# SPDX-License-Identifier: AGPL-3.0-or-later
"""The API service application. Modules add their routers here as they are built."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta

from datalab_common import envelope, events
from datalab_common.clock import Clock, SystemClock
from datalab_common.database import Database
from datalab_common.storage import LocalStorage
from datalab_common.web import create_app
from fastapi import FastAPI

from datalab_api.admin import service as admin
from datalab_api.auth import service as auth
from datalab_api.authz import service as authz
from datalab_api.catalogue import service as catalogue
from datalab_api.db import migrate
from datalab_api.documents import service as documents
from datalab_api.events import service as event_stream
from datalab_api.prepare import service as prepare
from datalab_api.sandbox_api import service as sandbox_api
from datalab_api.settings import ApiSettings

SERVICE = "api"


def build(
    settings: ApiSettings,
    database: Database,
    *,
    clock: Clock | None = None,
    authentication: auth.Authentication | None = None,
    masters: envelope.MasterKeys | None = None,
    signing: auth.signed.SigningKeys | None = None,
    accounts: auth.Accounts | None = None,
    valkey: events.Client | None = None,
    event_timing: event_stream.Timing | None = None,
    launcher: sandbox_api.LauncherClient | None = None,
) -> FastAPI:
    storage = LocalStorage(settings.storage_path)

    async def storage_ready() -> bool:
        return await asyncio.to_thread(storage.ready)

    async def database_ready() -> bool:
        # Not ready while the server is unreachable or a migration is pending.
        return await database.reachable() and not await migrate.pending(database.engine)

    app = create_app(
        SERVICE, clock=clock, readiness={"storage": storage_ready, "database": database_ready}
    )
    app.state.storage = storage
    app.state.database = database
    app.state.authentication = authentication
    # The master keys of the secrets envelope; None answers 503 where a secret is sealed.
    app.state.masters = masters
    # Invitations: only with the bundled identity server, through its administration client.
    app.state.bundled_identity = auth.bundled_issuer(settings)
    app.state.accounts = accounts
    app.include_router(auth.router)
    app.include_router(auth.profile_router)
    app.include_router(auth.token_router)
    app.include_router(catalogue.workspace_router)
    app.include_router(catalogue.member_router)
    app.include_router(catalogue.secret_router)
    app.include_router(catalogue.folder_router)
    app.include_router(catalogue.object_router)
    app.include_router(catalogue.folder_grant_router)
    app.include_router(catalogue.object_grant_router)
    app.include_router(catalogue.bin_workspace_router)
    app.include_router(catalogue.bin_object_router)
    app.include_router(catalogue.search_router)
    app.include_router(catalogue.home_router)
    # How long a deleted object stays in its recycle bin (FR-VER-004).
    app.state.recycle_bin = timedelta(days=settings.recycle_bin_days)
    # The object types of the modules (#63, decision 8); none is registered yet.
    app.state.object_types = catalogue.Registry()
    # Document tokens (#158): the keys are read from the secrets volume at start unless given.
    app.state.signing = documents.Signing(
        keys=signing,
        issuer=f"https://{settings.hostname}" if settings.hostname else None,
        path=None if signing is not None else settings.secrets_path,
    )
    # Sandboxes the service starts, and the listener they call, served on its own port by
    # `datalab_api.__main__` (WP-M1-43). Without a launcher no sandbox can be started.
    app.state.sandboxes = sandbox_api.Sandboxes(
        app.state.signing, clock or SystemClock(), launcher, dict(settings.launcher_images)
    )
    # The parser sandboxes of the file uploads (WP-M2-03), over the same sandboxes.
    app.state.parsers = sandbox_api.ParserRunner(app.state.sandboxes)
    app.state.sandbox_listener = sandbox_api.listener(
        app.state.sandboxes, database, clock or SystemClock()
    )
    app.include_router(documents.router)
    app.include_router(prepare.router)
    # The largest file a user may upload (FR-PREP-001).
    app.state.upload_max_bytes = settings.upload_max_bytes
    app.include_router(documents.versions_router)
    app.include_router(documents.commands_router)
    app.include_router(admin.invitation_router)
    app.include_router(admin.user_router)
    app.include_router(admin.group_router)
    app.include_router(admin.network_router)
    app.include_router(admin.settings_router)
    app.include_router(admin.workspace_router)
    # The operator's allowed outgoing destinations (DL_EGRESS_ALLOW; NFR-SEC-022).
    app.state.egress_operator = settings.egress_allow
    # Server events (realtime.md; #86): without Valkey, they behave as when it does not answer.
    app.state.events = events.Channel(valkey, clock or SystemClock())
    app.state.event_timing = event_timing or event_stream.Timing()
    app.include_router(event_stream.router)
    app.add_middleware(auth.RateLimitHeaders)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        # What runs beside the requests: the token keys, the sync service's sessions and its
        # refusals (#158). Without a host name nothing signs in and no token is issued.
        async with documents.serving(
            database,
            clock or SystemClock(),
            signing=app.state.signing if settings.hostname else None,
        ):
            yield

    app.router.lifespan_context = lifespan
    # Every API route declares what it requires, or the application does not start (#49).
    authz.check_declared(app)
    return app
