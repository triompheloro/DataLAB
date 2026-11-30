# SPDX-License-Identifier: AGPL-3.0-or-later
"""Run a service: its HTTP interface and, on a second port, its Prometheus metrics.

With `DL_INTERNAL_TLS=on` (the default) both listeners speak TLS 1.3 only and require a client
certificate of the service's expected callers (`tls.Files.accepted_callers`, NFR-SEC-001): a
call without TLS, or with any other certificate, is refused during the handshake.
"""

# datalab: internal-network — the service binds its own listening sockets
import asyncio
import socket
import ssl
from pathlib import Path
from typing import Final, cast

import uvicorn
from fastapi import FastAPI
from starlette.types import ASGIApp

from datalab_common import tls
from datalab_common.config import ServiceSettings
from datalab_common.logs import get_logger
from datalab_common.web import metrics_app

# The listeners bind the loopback address of the health check and the service's address on the
# internal network, never every interface: the API service joins the sandboxes' networks
# afterwards (and keeps them across a restart), and a sandbox must get no connection on its main
# and metrics ports (#185, decision 16). The internal address is found by the service's own name
# on that network (`DL_BIND_NAME`, its Compose service name): the container engine's DNS answers
# with the address of the network that name belongs to, whatever other networks are attached. The
# API service's sandbox listener is the one that serves the sandboxes' networks.
LOOPBACK: Final = "127.0.0.1"
# `DL_BIND_NAME=loopback`: listen on the loopback only, outside a container (development, tests).
LOOPBACK_ONLY: Final = "loopback"
log = get_logger(__name__)


class BindError(RuntimeError):
    """The service has no address to listen on but the loopback: it must not start."""


def internal_addresses(name: str) -> list[str]:
    """The non-loopback IPv4 addresses that `name` has for this container."""
    try:
        found = socket.getaddrinfo(name, None, socket.AF_INET, socket.SOCK_STREAM) if name else []
    except OSError:
        found = []
    return sorted({str(item[4][0]) for item in found if not str(item[4][0]).startswith("127.")})


def _sockets(port: int, name: str) -> list[socket.socket]:
    """Listening sockets on the loopback and on the internal address(es) of this container."""
    found = []
    only = name == LOOPBACK_ONLY
    for address in [LOOPBACK, *([] if only else internal_addresses(name))]:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((address, port))
        except OSError:
            sock.close()  # an address of another replica of the name
            if address == LOOPBACK:
                raise
            continue
        sock.set_inheritable(True)
        found.append(sock)
    if len(found) < (1 if only else 2):
        for sock in found:
            sock.close()
        raise BindError(
            f"no internal address to listen on: DL_BIND_NAME={name!r} gives none of the container's"
        )
    if only:
        log.warning("server.loopback_only", "Listening on the loopback only (DL_BIND_NAME)")
    log.info(
        "server.bound",
        "Listening",
        port=port,
        addresses=[sock.getsockname()[0] for sock in found],
    )
    return found


def _server(app: ASGIApp, port: int, level: str, secrets: Path | None = None) -> uvicorn.Server:
    """A server for `app`; with `secrets`, TLS with the certificates found there."""
    found = tls.files(secrets) if secrets is not None else None
    config = uvicorn.Config(
        app,
        host=LOOPBACK,
        port=port,
        log_config=None,
        log_level=level,
        access_log=False,
        # Forwarded headers are not trusted from any peer: the gateway sets what services read.
        proxy_headers=False,
        server_header=False,
        ssl_certfile=str(found.certificate) if found else None,
        ssl_keyfile=str(found.key) if found else None,
        ssl_ca_certs=str(found.accepted_callers) if found else None,
        ssl_cert_reqs=ssl.CERT_REQUIRED if found else ssl.CERT_NONE,
    )
    if found is not None:
        # uvicorn makes the context from the files when it loads; TLS 1.3 is then required.
        config.load()
        cast("ssl.SSLContext", config.ssl).minimum_version = ssl.TLSVersion.TLSv1_3
    return uvicorn.Server(config)


async def serve(app: FastAPI, settings: ServiceSettings) -> None:
    secrets = settings.secrets_path if settings.internal_tls else None
    main = _server(app, settings.http_port, settings.log_level, secrets)
    metrics = _server(metrics_app(app), settings.metrics_port, settings.log_level, secrets)
    await asyncio.gather(
        main.serve(_sockets(settings.http_port, settings.bind_name)),
        metrics.serve(_sockets(settings.metrics_port, settings.bind_name)),
    )
