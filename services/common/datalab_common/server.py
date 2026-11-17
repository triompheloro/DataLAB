# SPDX-License-Identifier: AGPL-3.0-or-later
"""Run a service: its HTTP interface and, on a second port, its Prometheus metrics."""

import asyncio
from typing import Final

import uvicorn
from fastapi import FastAPI
from starlette.types import ASGIApp

from datalab_common.config import ServiceSettings
from datalab_common.web import metrics_app

# Each service has its own network namespace in its container; Compose publishes only the
# gateway's ports, so listening on every interface of the container exposes nothing more.
ALL_INTERFACES: Final = "0.0.0.0"  # noqa: S104


def _server(app: ASGIApp, port: int, level: str) -> uvicorn.Server:
    config = uvicorn.Config(
        app,
        host=ALL_INTERFACES,
        port=port,
        log_config=None,
        log_level=level,
        access_log=False,
        # Forwarded headers are not trusted from any peer: the gateway sets what services read.
        proxy_headers=False,
        server_header=False,
    )
    return uvicorn.Server(config)


async def serve(app: FastAPI, settings: ServiceSettings) -> None:
    main = _server(app, settings.http_port, settings.log_level)
    metrics = _server(metrics_app(app), settings.metrics_port, settings.log_level)
    await asyncio.gather(main.serve(), metrics.serve())
