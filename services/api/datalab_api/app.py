# SPDX-License-Identifier: AGPL-3.0-or-later
"""The API service application. Modules add their routers here as they are built."""

import asyncio

from datalab_common.clock import Clock
from datalab_common.storage import LocalStorage
from datalab_common.web import create_app
from fastapi import FastAPI

from datalab_api.settings import ApiSettings

SERVICE = "api"


def build(settings: ApiSettings, *, clock: Clock | None = None) -> FastAPI:
    storage = LocalStorage(settings.storage_path)

    async def storage_ready() -> bool:
        return await asyncio.to_thread(storage.ready)

    app = create_app(SERVICE, clock=clock, readiness={"storage": storage_ready})
    app.state.storage = storage
    return app
