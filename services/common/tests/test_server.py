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

    monkeypatch.setattr(server, "_sockets", lambda port: [])

    monkeypatch.setattr(uvicorn.Server, "serve", fake_serve)
    settings = config.load(
        config.ServiceSettings,
        {"DL_HTTP_PORT": "8001", "DL_METRICS_PORT": "9101", "DL_INTERNAL_TLS": "off"},
    )
    await server.serve(create_app("test", clock=clock), settings)
    assert sorted(served) == [8001, 9101]


@pytest.mark.req("NFR-SEC-020")
def test_a_service_listens_on_the_loopback_and_its_own_address_never_on_every_interface(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A sandbox's network is joined after the start: it must get no connection (#185, 16)."""
    monkeypatch.setattr(socket, "gethostbyname", lambda name: "172.18.0.9")
    assert server.bind_addresses() == ["127.0.0.1", "172.18.0.9"]
    assert "0.0.0.0" not in server.bind_addresses()  # noqa: S104
    monkeypatch.setattr(socket, "gethostbyname", lambda name: "127.0.0.1")
    assert server.bind_addresses() == ["127.0.0.1"]

    def unresolved(name: str) -> str:
        raise OSError("no address")

    monkeypatch.setattr(socket, "gethostbyname", unresolved)
    assert server.bind_addresses() == ["127.0.0.1"]


@pytest.mark.req("NFR-SEC-020")
def test_the_sockets_of_a_service_are_bound_to_those_addresses_only() -> None:
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    found = server._sockets(port)
    try:
        assert {sock.getsockname()[0] for sock in found} <= set(server.bind_addresses())
        assert all(sock.getsockname()[0] != "0.0.0.0" for sock in found)  # noqa: S104
    finally:
        for sock in found:
            sock.close()
