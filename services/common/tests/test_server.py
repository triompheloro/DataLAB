# SPDX-License-Identifier: AGPL-3.0-or-later
import socket

import pytest
import uvicorn
from datalab_common import config, server
from datalab_common.clock import ManualClock
from datalab_common.web import create_app


def test_a_server_logs_through_datalab_and_trusts_no_forwarded_header() -> None:
    built = server._server(create_app("test"), 8000, "info")
    assert built.config.port == 8000
    assert built.config.log_config is None
    assert built.config.access_log is False
    assert built.config.proxy_headers is False
    assert built.config.server_header is False


@pytest.mark.anyio
@pytest.mark.req("NFR-OPS-004")
async def test_the_service_and_its_metrics_are_served_on_their_ports(
    monkeypatch: pytest.MonkeyPatch, clock: ManualClock
) -> None:
    served: list[int] = []

    async def fake_serve(self: uvicorn.Server, sockets: list[socket.socket] | None = None) -> None:
        served.append(self.config.port)

    monkeypatch.setattr(server, "_sockets", lambda port, name: [])

    monkeypatch.setattr(uvicorn.Server, "serve", fake_serve)
    settings = config.load(
        config.ServiceSettings,
        {"DL_HTTP_PORT": "8001", "DL_METRICS_PORT": "9101", "DL_INTERNAL_TLS": "off"},
    )
    await server.serve(create_app("test", clock=clock), settings)
    assert sorted(served) == [8001, 9101]


def answers(monkeypatch: pytest.MonkeyPatch, *addresses: str) -> None:
    def resolve(name: str, *rest: object) -> list[tuple[int, int, int, str, tuple[str, int]]]:
        if not addresses:
            raise socket.gaierror("no such name")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, 0)) for a in addresses]

    monkeypatch.setattr(socket, "getaddrinfo", resolve)


@pytest.mark.req("NFR-SEC-020")
def test_the_internal_address_is_the_one_of_the_service_name_never_a_loopback_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A container that still holds sandbox networks after a restart has several addresses: the
    engine's DNS answers the service's name with the one of the internal network (#185, 16)."""
    answers(monkeypatch, "172.18.0.9", "127.0.1.1")
    assert server.internal_addresses("api") == ["172.18.0.9"]
    assert server.internal_addresses("") == []
    answers(monkeypatch)
    assert server.internal_addresses("api") == []


@pytest.mark.req("NFR-SEC-020")
def test_a_service_without_an_internal_address_does_not_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    answers(monkeypatch)
    with pytest.raises(server.BindError):
        server._sockets(0, "api")
    with pytest.raises(server.BindError):
        server._sockets(0, "")


@pytest.mark.req("NFR-SEC-020")
def test_the_sockets_are_bound_to_the_loopback_and_the_internal_address_only() -> None:
    found = server._sockets(0, server.LOOPBACK_ONLY)
    names = [sock.getsockname()[0] for sock in found]
    for sock in found:
        sock.close()
    # Never every interface: only the loopback here, and an internal address elsewhere.
    assert names == ["127.0.0.1"]


@pytest.mark.req("NFR-SEC-020")
def test_an_address_of_the_name_that_is_not_this_containers_is_skipped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(server, "internal_addresses", lambda name: ["127.0.0.2", "203.0.113.5"])
    found = server._sockets(0, "api")
    names = [sock.getsockname()[0] for sock in found]
    for sock in found:
        sock.close()
    assert names == ["127.0.0.1", "127.0.0.2"]
