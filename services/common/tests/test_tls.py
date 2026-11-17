# SPDX-License-Identifier: AGPL-3.0-or-later
"""TLS between services (WP-M1-05, acceptance criterion 6)."""

import asyncio
import socket
import ssl
from pathlib import Path

import httpx
import pytest
import uvicorn
from datalab_common import server, tls
from datalab_common.testing import issue_certificates
from datalab_common.web import create_app

pytestmark = pytest.mark.req("NFR-SEC-001")


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
        return port


def test_a_client_context_requires_tls_1_3_and_checks_the_name(tmp_path: Path) -> None:
    issue_certificates(tmp_path, ["api"])
    context = tls.client_context(tmp_path / "api")
    assert context.minimum_version == ssl.TLSVersion.TLSv1_3
    assert context.check_hostname
    assert context.verify_mode == ssl.CERT_REQUIRED


def test_a_server_requires_tls_1_3_and_a_client_certificate(tmp_path: Path) -> None:
    issue_certificates(tmp_path, ["api"])
    built = server._server(create_app("test"), 8000, "info", tmp_path / "api")
    assert built.config.ssl is not None
    assert built.config.ssl.minimum_version == ssl.TLSVersion.TLSv1_3
    assert built.config.ssl.verify_mode == ssl.CERT_REQUIRED


@pytest.mark.anyio
async def test_calls_without_tls_or_with_an_unknown_certificate_are_refused(
    tmp_path: Path,
) -> None:
    issue_certificates(tmp_path / "ours", ["api", "gateway"])
    issue_certificates(tmp_path / "other", ["gateway"])
    port = free_port()
    running = server._server(create_app("test"), port, "warning", tmp_path / "ours" / "api")
    task = asyncio.create_task(running.serve())
    try:
        while not running.started:
            await asyncio.sleep(0.02)
        address = f"https://api:{port}/healthz"

        def call(context: ssl.SSLContext | bool, url: str = address) -> int:
            transport = httpx.HTTPTransport(verify=context)
            with httpx.Client(transport=transport) as client:
                # "api" is resolved to the loopback address, keeping the name the certificate
                # holds, as on the internal network.
                request = client.build_request("GET", url, extensions={"sni_hostname": "api"})
                request.url = request.url.copy_with(host="127.0.0.1")
                request.headers["host"] = "api"
                return client.send(request).status_code

        ours = tls.client_context(tmp_path / "ours" / "gateway")
        ours.check_hostname = False  # reached by address in this test; the authority is checked
        assert await asyncio.to_thread(call, ours) == 200
        with pytest.raises(httpx.HTTPError):
            await asyncio.to_thread(call, False, f"http://127.0.0.1:{port}/healthz")
        # A foreign client certificate, from a client that trusts this server's authority: the
        # handshake fails because the server refuses the client, not the other way round.
        stranger = ssl.create_default_context(cafile=str(tmp_path / "ours" / "ca.pem"))
        stranger.load_cert_chain(
            str(tmp_path / "other/gateway/tls/cert.pem"),
            str(tmp_path / "other/gateway/tls/key.pem"),
        )
        stranger.check_hostname = False
        with pytest.raises(httpx.HTTPError):
            await asyncio.to_thread(call, stranger)
        anonymous = ssl.create_default_context(cafile=str(tmp_path / "ours" / "ca.pem"))
        anonymous.check_hostname = False
        with pytest.raises(httpx.HTTPError):
            await asyncio.to_thread(call, anonymous)
    finally:
        running.should_exit = True
        await task


def test_uvicorn_is_given_no_tls_when_it_is_off() -> None:
    built = server._server(create_app("test"), 8000, "info")
    assert isinstance(built, uvicorn.Server)
    assert built.config.ssl_certfile is None


@pytest.mark.anyio
async def test_a_server_with_a_callers_authority_accepts_only_its_certificates(
    tmp_path: Path,
) -> None:
    issue_certificates(tmp_path / "ours", ["api", "migrate"])
    issue_certificates(tmp_path / "callers", ["gateway"])
    api = tmp_path / "ours" / "api"
    (api / "tls" / "callers.pem").write_bytes((tmp_path / "callers" / "ca.pem").read_bytes())
    assert tls.files(api).accepted_callers == api / "tls" / "callers.pem"
    port = free_port()
    running = server._server(create_app("test"), port, "warning", api)
    task = asyncio.create_task(running.serve())
    try:
        while not running.started:
            await asyncio.sleep(0.02)

        def call(certificate_folder: Path) -> int:
            context = ssl.create_default_context(cafile=str(tmp_path / "ours" / "ca.pem"))
            context.load_cert_chain(
                str(certificate_folder / "cert.pem"), str(certificate_folder / "key.pem")
            )
            context.check_hostname = False
            with httpx.Client(verify=context) as client:
                return client.get(f"https://127.0.0.1:{port}/healthz").status_code

        assert await asyncio.to_thread(call, tmp_path / "callers/gateway/tls") == 200
        with pytest.raises(httpx.HTTPError):
            await asyncio.to_thread(call, tmp_path / "ours/migrate/tls")
    finally:
        running.should_exit = True
        await task
