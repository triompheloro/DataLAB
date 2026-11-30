# SPDX-License-Identifier: AGPL-3.0-or-later
"""The sandbox listener (resources.md, "Sandbox listener"; docs/05-api).

An application of its own on its own port, which only sandboxes reach, each on its own network
(#185, decision 6). It speaks plain HTTP: a sandbox holds no certificate, and the only things on
its network are the sandbox and this service. It accepts one credential, a sandbox token of a
sandbox that lives, presented from the address that sandbox has on its own network: the listener
is bound to every interface, so a call from the internal network (or from another sandbox's
network) is refused whatever it carries. A session, a personal token or any other token is
refused, and a refusal of a token is audited with its reason (never its value). Data access
operations are WP-M5-03.
"""

import contextlib
import ipaddress
from typing import Annotated, Final

import uvicorn
from datalab_common.clock import Clock
from datalab_common.database import Database
from datalab_common.errors import NotAuthenticatedError
from datalab_common.web import create_app
from fastapi import Depends, FastAPI, Request

from datalab_api.audit import service as audit
from datalab_api.audit.schemas import Actor, Auth, Entry
from datalab_api.sandbox_api.sandboxes import Sandboxes, TokenRejectedError
from datalab_api.sandbox_api.schemas import Context, Subject

SERVICE: Final = "sandbox_listener"
BEARER: Final = "bearer "
# Every interface of the container: each sandbox network is another interface of it. Which peer
# may call is decided per request (`Sandboxes.authenticate`): the address of the sandbox.
ALL_INTERFACES: Final = "0.0.0.0"  # noqa: S104


def build(sandboxes: Sandboxes, database: Database, clock: Clock) -> FastAPI:
    app = create_app(SERVICE, clock=clock)

    async def sandbox(request: Request) -> Subject:
        header = request.headers.get("authorization", "")
        if header[: len(BEARER)].lower() != BEARER:
            raise NotAuthenticatedError()
        try:
            return await sandboxes.authenticate(
                header[len(BEARER) :].strip(), request.client.host if request.client else None
            )
        except TokenRejectedError as error:
            await audit.record_refused(
                database,
                Entry(
                    event="auth.token_rejected",
                    actor=Actor.system(),
                    auth=Auth.sandbox_token(),
                    outcome="denied",
                    details={"reason": error.reason},
                    source_addr=_address(request),
                ),
            )
            raise NotAuthenticatedError() from None

    @app.get("/sandbox/v1/context")
    async def context(who: Annotated[Subject, Depends(sandbox)]) -> Context:
        """The sandbox's subject: the running user, the workspace, the object and the sandbox."""
        return Context(
            user_id=who.user_id,
            workspace_id=who.workspace_id,
            object_id=who.object_id,
            sandbox_id=who.sandbox_id,
        )

    return app


def _address(request: Request) -> str | None:
    found = request.client.host if request.client else None
    with contextlib.suppress(ValueError):
        return str(ipaddress.ip_address(found or ""))
    return None


def server(app: FastAPI, port: int, level: str) -> uvicorn.Server:
    """The listener's server: plain HTTP, no access log (no token is in a log line)."""
    return uvicorn.Server(
        uvicorn.Config(
            app,
            host=ALL_INTERFACES,
            port=port,
            log_config=None,
            log_level=level,
            access_log=False,
            proxy_headers=False,
            server_header=False,
        )
    )
