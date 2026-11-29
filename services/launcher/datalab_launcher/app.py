# SPDX-License-Identifier: AGPL-3.0-or-later
"""The launcher's HTTP interface (sandbox.md, "Launcher"): create, stop, status, list.

There is no user here: the callers are the API service and the worker, which the TLS layer admits
by their certificates (`datalab_common.server`), and no other service reaches this port.
"""

from collections.abc import Sequence
from typing import Annotated, Final

from datalab_common.web import create_app
from fastapi import FastAPI, Path, Query
from prometheus_client import Gauge

from datalab_launcher.service import Launcher, SandboxStatus
from datalab_launcher.settings import LauncherSettings
from datalab_launcher.templates import IDENTIFIER, CreateRequest

SERVICE: Final = "launcher"
SandboxId = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]


def build(launcher: Launcher, settings: LauncherSettings) -> FastAPI:
    app = create_app(SERVICE, clock=launcher.clock)
    running = Gauge(
        "datalab_launcher_sandboxes",
        "Sandboxes this launcher owns",
        registry=app.state.datalab.registry,
    )
    running.set_function(lambda: len(launcher.owned))

    @app.post("/v1/sandboxes", status_code=201)
    async def create(request: CreateRequest) -> SandboxStatus:
        return await launcher.create(request)

    @app.get("/v1/sandboxes")
    async def listing(
        workspace_id: Annotated[str, Query(pattern=IDENTIFIER)],
    ) -> Sequence[SandboxStatus]:
        return await launcher.list(workspace_id)

    @app.get("/v1/sandboxes/{sandbox_id}")
    async def status(sandbox_id: SandboxId) -> SandboxStatus:
        return await launcher.status(sandbox_id)

    @app.delete("/v1/sandboxes/{sandbox_id}")
    async def stop(sandbox_id: SandboxId) -> SandboxStatus:
        return await launcher.stop(sandbox_id)

    return app
