# SPDX-License-Identifier: AGPL-3.0-or-later
"""The sync service's exposure in the installed stack (WP-M1-38, acceptance criterion 5; #158,
decisions 6, 15 and 18; T-API-08, T-API-15, T-API-16).

Each refusal is checked against the same attempt made correctly, which succeeds: a call is refused
for the reason under test, not for another one.
"""

import base64
import os
import socket
import ssl
from collections.abc import Iterator
from typing import Final

import pytest
from datalab_common.testing_stack import HOSTNAME, Stack

DOCUMENT: Final = "00000000-0000-7000-8000-000000000001"


def upgrade(stack: Stack, origin: str | None) -> str:
    """The status line the gateway answers to a WebSocket upgrade of a document."""
    context = ssl.create_default_context(cafile=str(stack.authority))
    lines = [
        f"GET /sync/v1/{DOCUMENT} HTTP/1.1",
        f"Host: {HOSTNAME}",
        "Upgrade: websocket",
        "Connection: Upgrade",
        f"Sec-WebSocket-Key: {base64.b64encode(os.urandom(16)).decode()}",
        "Sec-WebSocket-Version: 13",
    ]
    if origin is not None:
        lines.append(f"Origin: {origin}")
    with socket.create_connection((HOSTNAME, 443), timeout=10) as raw:
        with context.wrap_socket(raw, server_hostname=HOSTNAME) as secured:
            secured.sendall(("\r\n".join(lines) + "\r\n\r\n").encode())
            return secured.recv(4096).split(b"\r\n", 1)[0].decode()


@pytest.fixture
def sync_stopped(stack: Stack) -> Iterator[None]:
    """The sync service stopped, so that only the gateway can answer; started again afterwards."""
    stack.compose("stop", "sync")
    try:
        yield
    finally:
        stack.compose("up", "--detach", "--wait", "sync")


@pytest.mark.req("T-API-08")
@pytest.mark.req("T-API-15")
@pytest.mark.parametrize(
    "origin",
    [
        "https://evil.example",
        "http://localhost",
        "https://localhost:8443",
        "https://localhost.evil.example",
        "null",
        None,
    ],
)
def test_a_foreign_or_missing_origin_is_refused_at_the_gateway(
    stack: Stack, sync_stopped: None, origin: str | None
) -> None:
    # With the service stopped, the gateway's own answer is the only one there can be: a request
    # it let through would be a 502 or 503, not the refusal.
    assert " 403 " in upgrade(stack, origin)
    assert any(code in upgrade(stack, f"https://{HOSTNAME}") for code in (" 502 ", " 503 "))


@pytest.mark.req("T-API-08")
def test_the_applications_own_origin_is_let_through_the_gateway(stack: Stack) -> None:
    assert " 101 " in upgrade(stack, f"https://{HOSTNAME}")
    assert " 403 " in upgrade(stack, "https://evil.example")


# Run in a container on the internal network, with the secrets volume read-only.
LISTENERS = r"""
import socket, ssl

SECRETS = "/run/secrets/datalab"

def context(folder=None):
    found = ssl.create_default_context(cafile=f"{SECRETS}/gateway/tls/ca.pem")
    if folder:
        found.load_cert_chain(f"{folder}/cert.pem", f"{folder}/key.pem")
    return found

def get(port, path, folder=None, plain=False):
    try:
        with socket.create_connection(("sync", port), timeout=5) as raw:
            link = raw if plain else context(folder).wrap_socket(raw, server_hostname="sync")
            link.sendall(f"GET {path} HTTP/1.1\r\nHost: sync\r\nConnection: close\r\n\r\n".encode())
            return link.recv(100000).decode(errors="replace")
    except OSError:
        return ""

gateway = f"{SECRETS}/gateway/tls"
for port in (9101,):
    for path in ("/healthz", "/readyz"):
        assert get(port, path, gateway).startswith("HTTP/1.1 200"), (port, path)
metrics = get(9101, "/metrics", gateway)
for name in ("dl_sync_connections", "dl_sync_documents_loaded", "dl_sync_updates_stored_total",
             "dl_sync_refusals_total"):
    assert name in metrics, name
for port in (8081, 9101):
    # no TLS, no certificate, and a certificate of the installation's other services
    assert not get(port, "/healthz", plain=True).startswith("HTTP/"), ("plain", port)
    assert not get(port, "/healthz").startswith("HTTP/"), ("no certificate", port)
    for service in ("api", "postgres", "keycloak"):
        folder = f"{SECRETS}/{service}/tls"
        try:
            answer = get(port, "/healthz", folder)
        except (OSError, FileNotFoundError):
            answer = ""
        assert not answer.startswith("HTTP/"), (service, port)
print("listeners ok")
"""


@pytest.mark.req("T-API-15")
@pytest.mark.req("NFR-OPS-004")
def test_the_listeners_answer_only_the_gateway_and_the_probe_over_tls(stack: Stack) -> None:
    found = stack.docker(
        "run",
        "--rm",
        "--network",
        f"{stack.project}_internal",
        "--read-only",
        "-v",
        f"{stack.project}_secrets:/run/secrets/datalab:ro",
        "--entrypoint",
        "python",
        "datalab/api:dev",
        "-c",
        LISTENERS,
        check=False,
    )
    assert "listeners ok" in found.stdout, found.stdout + found.stderr


@pytest.mark.req("T-API-16")
def test_the_sync_services_role_is_a_member_of_datalab_sync_and_holds_nothing_else(
    stack: Stack,
) -> None:
    query = (
        "SELECT rolcanlogin, rolsuper, rolcreaterole, rolcreatedb, rolbypassrls, "
        "pg_has_role(oid, 'datalab_sync', 'member'), pg_has_role(oid, 'datalab_app', 'member'), "
        "pg_has_role(oid, 'datalab_owner', 'member') "
        "FROM pg_roles WHERE rolname = 'datalab_sync_login'"
    )
    found = stack.compose(
        "exec", "-T", "postgres", "psql", "-U", "postgres", "-d", "datalab", "-At", "-c", query
    )
    # Logs in, is a member of datalab_sync, and of neither the services' role nor the owner.
    assert found.stdout.strip() == "t|f|f|f|f|t|f|f"
