# SPDX-License-Identifier: AGPL-3.0-or-later
"""Network exposure of an installed stack (WP-M1-05, acceptance criteria 2, 3 and 6).

Each refusal is checked against the same attempt with valid credentials, which succeeds: a call
is refused for the reason under test, not for another one.
"""

import ipaddress
import json
import secrets
import ssl
from collections.abc import Callable, Iterator
from pathlib import Path

import httpx
import pytest
from datalab_common.testing import issue_certificates
from datalab_common.testing_stack import Stack


@pytest.mark.req("NFR-SEC-036")
@pytest.mark.req("T-NET-04")
def test_only_443_and_80_are_published_on_ipv4_and_80_only_redirects(stack: Stack) -> None:
    bindings = set()
    for entry in stack.containers():
        inspected = json.loads(stack.docker("inspect", str(entry["ID"])).stdout)[0]
        for port, published in (inspected["HostConfig"]["PortBindings"] or {}).items():
            for binding in published:
                bindings.add((entry["Service"], port, binding["HostIp"], binding["HostPort"]))
    # IPv4 only: an IPv6 client relayed by Docker's proxy would hide its address (NFR-SEC-036).
    every_ipv4_address = str(ipaddress.IPv4Address(0))
    assert bindings == {
        ("gateway", "8443/tcp", every_ipv4_address, "443"),
        ("gateway", "8080/tcp", every_ipv4_address, "80"),
    }
    response = httpx.get("http://127.0.0.1/healthz", headers={"host": "localhost"}, timeout=10)
    assert response.status_code == 308
    assert response.headers["location"] == "https://localhost/healthz"
    assert "server" not in response.headers


def api_request_lines(stack: Stack) -> int:
    logs = stack.compose("logs", "--no-color", "api").stdout
    return sum('"event":"http.request"' in line for line in logs.splitlines())


@pytest.fixture
def gateway_with(stack: Stack) -> Iterator[Callable[..., None]]:
    """Restart the gateway with extra configuration lines; restored afterwards."""
    original = stack.env_file.read_text(encoding="utf-8")

    def apply(*lines: str) -> None:
        stack.env_file.write_text(original + "\n" + "\n".join(lines) + "\n", encoding="utf-8")
        stack.compose("up", "--detach", "--force-recreate", "--wait", "gateway")

    yield apply
    stack.env_file.write_text(original, encoding="utf-8")
    stack.compose("up", "--detach", "--force-recreate", "--wait", "gateway")


def https(stack: Stack, path: str, headers: dict[str, str] | None = None) -> httpx.Response:
    context = ssl.create_default_context(cafile=str(stack.authority))
    return httpx.get(f"https://localhost{path}", verify=context, headers=headers, timeout=10)


@pytest.mark.req("NFR-SEC-036")
def test_a_client_outside_the_allowed_ranges_is_refused_before_the_api(
    stack: Stack, gateway_with: Callable[..., None]
) -> None:
    # Only a documentation range is allowed: this test's address is outside it.
    gateway_with("DL_ALLOWED_CLIENT_RANGES=192.0.2.0/24")
    before = api_request_lines(stack)
    with pytest.raises(httpx.HTTPError):
        https(stack, "/api/v1/no-such-page")
    with pytest.raises(httpx.HTTPError):
        httpx.get("http://127.0.0.1/api/v1/no-such-page", headers={"host": "localhost"}, timeout=10)
    assert api_request_lines(stack) == before
    # The control: the same request from an allowed address reaches the API and is logged (an
    # address outside /api is the web application's, served by the gateway itself).
    gateway_with("DL_ALLOWED_CLIENT_RANGES=0.0.0.0/0")
    assert https(stack, "/api/v1/no-such-page").status_code == 404
    assert api_request_lines(stack) == before + 1


@pytest.mark.req("NFR-SEC-036")
def test_forwarded_addresses_count_only_from_trusted_proxies_and_cannot_be_spoofed(
    stack: Stack, gateway_with: Callable[..., None]
) -> None:
    # This test's requests arrive from Docker's bridge, here the trusted proxy.
    gateway_with("DL_ALLOWED_CLIENT_RANGES=10.0.0.0/8", "DL_TRUSTED_PROXIES=172.16.0.0/12")
    assert https(stack, "/healthz", {"X-Forwarded-For": "10.1.1.1"}).status_code == 200
    with pytest.raises(httpx.HTTPError):
        https(stack, "/healthz", {"X-Forwarded-For": "203.0.113.5"})
    # A client prepending an allowed address is still the right-most untrusted one.
    with pytest.raises(httpx.HTTPError):
        https(stack, "/healthz", {"X-Forwarded-For": "10.1.1.1, 203.0.113.5"})
    with pytest.raises(httpx.HTTPError):
        https(stack, "/healthz")


def remaining_sign_ins(stack: Stack, forwarded: str) -> int:
    answer = https(stack, "/api/v1/auth/start", {"X-Forwarded-For": forwarded})
    assert answer.status_code == 302, answer.text
    return int(answer.headers["RateLimit-Remaining"])


def test_behind_a_trusted_proxy_the_api_keys_each_client_on_its_own_address(
    stack: Stack, gateway_with: Callable[..., None]
) -> None:
    """The sign-in limit is per client, not per proxy (authentication.md, "Rate limit
    details"): the gateway passes on the address it resolved, not the proxy's."""
    gateway_with("DL_ALLOWED_CLIENT_RANGES=10.0.0.0/8", "DL_TRUSTED_PROXIES=172.16.0.0/12")
    first = remaining_sign_ins(stack, "10.2.0.1")
    assert remaining_sign_ins(stack, "10.2.0.1") == first - 1
    assert remaining_sign_ins(stack, "10.2.0.2") == first


PROBE = r"""
import asyncio, socket, ssl, sys

def http_get(raw):
    raw.sendall(b"GET /healthz HTTP/1.1\r\nHost: api\r\nConnection: close\r\n\r\n")
    return raw.recv(200)

def context_for(folder, trusted):
    context = ssl.create_default_context(cafile=trusted)
    context.load_cert_chain(f"{folder}/cert.pem", f"{folder}/key.pem")
    return context

def over_tls(host, port, folder, trusted, send):
    with socket.create_connection((host, port), timeout=5) as raw:
        with context_for(folder, trusted).wrap_socket(raw, server_hostname=host) as s:
            return send(s)

def valkey_ping(password):
    def send(s):
        s.sendall(f"AUTH {password}\r\nPING\r\n".encode())
        answer = b""
        while answer.count(b"\r\n") < 2:
            chunk = s.recv(100)
            if not chunk:
                break
            answer += chunk
        return answer
    return send

async def database(user, password, tls_context):
    import asyncpg
    connection = await asyncpg.connect(host="postgres", user=user, database="datalab",
                                       password=password, ssl=tls_context, timeout=5)
    await connection.close()

case, folder, trusted, user, password = sys.argv[1:6]
try:
    if case == "api":
        answer = over_tls("api", 8000, folder, trusted, http_get)
        accepted = answer.startswith(b"HTTP/1.1 200")
    elif case == "api-plain":
        with socket.create_connection(("api", 8000), timeout=5) as raw:
            accepted = http_get(raw).startswith(b"HTTP/1.1 200")
    elif case == "valkey":
        accepted = b"+PONG" in over_tls("valkey", 6379, folder, trusted, valkey_ping(password))
    elif case == "valkey-plain":
        with socket.create_connection(("valkey", 6379), timeout=5) as raw:
            accepted = b"+PONG" in valkey_ping(password)(raw)
    elif case == "postgres":
        asyncio.run(database(user, password, context_for(folder, trusted)))
        accepted = True
    elif case == "postgres-plain":
        asyncio.run(database(user, password, False))
        accepted = True
    else:
        raise SystemExit(f"unknown case {case}")
except Exception as error:
    print(type(error).__name__, error)
    accepted = False
print("accepted" if accepted else "refused")
"""


@pytest.fixture(scope="module")
def credentials(stack: Stack, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Copies of the services' credentials, and a certificate from a foreign authority, laid out
    for the probe container."""
    folder = tmp_path_factory.mktemp("probe")
    issue_certificates(folder / "foreign", ["api"])
    files = {
        "authority.pem": "authority.pem",
        "api/cert.pem": "api/tls/cert.pem",
        "api/key.pem": "api/tls/key.pem",
        "migrate/cert.pem": "migrate/tls/cert.pem",
        "migrate/key.pem": "migrate/tls/key.pem",
        "gateway/cert.pem": "gateway/tls/cert.pem",
        "gateway/key.pem": "gateway/tls/key.pem",
        "probe/cert.pem": "api/tls/probe/cert.pem",
        "probe/key.pem": "api/tls/probe/key.pem",
    }
    for target, source in files.items():
        (folder / target).parent.mkdir(parents=True, exist_ok=True)
        (folder / target).write_text(stack.secret(source), encoding="utf-8")
    (folder / "stranger").mkdir()
    for name in ("cert.pem", "key.pem"):
        (folder / "stranger" / name).write_bytes((folder / "foreign/api/tls" / name).read_bytes())
    (folder / "probe.py").write_text(PROBE, encoding="utf-8")
    for path in folder.rglob("*"):
        path.chmod(0o755 if path.is_dir() else 0o644)
    folder.chmod(0o755)
    return folder


def probe(
    stack: Stack, credentials: Path, case: str, identity: str, user: str = "", password: str = ""
) -> str:
    result = stack.docker(
        "run",
        "--rm",
        "--network",
        f"{stack.project}_internal",
        "--read-only",
        "-v",
        f"{credentials}:/probe:ro",
        "--entrypoint",
        "python",
        "datalab/api:dev",
        "/probe/probe.py",
        case,
        f"/probe/{identity}",
        "/probe/authority.pem",
        user,
        password,
        check=False,
    )
    return result.stdout.strip().splitlines()[-1]


@pytest.mark.req("NFR-SEC-001")
@pytest.mark.req("T-NET-04")
def test_the_api_accepts_only_its_callers_over_tls(stack: Stack, credentials: Path) -> None:
    assert probe(stack, credentials, "api", "gateway") == "accepted"
    assert probe(stack, credentials, "api", "probe") == "accepted"
    assert probe(stack, credentials, "api-plain", "gateway") == "refused"
    # Certificates of the installation that are not the API's callers, and a foreign one.
    assert probe(stack, credentials, "api", "migrate") == "refused"
    assert probe(stack, credentials, "api", "stranger") == "refused"


@pytest.mark.req("NFR-SEC-001")
@pytest.mark.req("T-NET-04")
def test_postgres_accepts_each_role_only_from_its_service_over_tls(
    stack: Stack, credentials: Path
) -> None:
    services = stack.secret("postgres/services_password")
    owner = stack.secret("postgres/owner_password")
    assert probe(stack, credentials, "postgres", "api", "datalab", services) == "accepted"
    assert probe(stack, credentials, "postgres", "migrate", "datalab_owner", owner) == "accepted"
    # The right password is not enough without TLS, with another service's certificate, with
    # the gateway's, or with a foreign one.
    assert probe(stack, credentials, "postgres-plain", "api", "datalab", services) == "refused"
    assert probe(stack, credentials, "postgres", "migrate", "datalab", services) == "refused"
    assert probe(stack, credentials, "postgres", "api", "datalab_owner", owner) == "refused"
    assert probe(stack, credentials, "postgres", "gateway", "datalab", services) == "refused"
    assert probe(stack, credentials, "postgres", "stranger", "datalab", services) == "refused"


@pytest.mark.req("NFR-SEC-001")
@pytest.mark.req("T-NET-04")
def test_valkey_needs_tls_a_certificate_of_the_installation_and_its_password(
    stack: Stack, credentials: Path
) -> None:
    password = stack.secret("valkey/password")
    assert probe(stack, credentials, "valkey", "api", password=password) == "accepted"
    assert probe(stack, credentials, "valkey-plain", "api", password=password) == "refused"
    assert probe(stack, credentials, "valkey", "stranger", password=password) == "refused"
    assert probe(stack, credentials, "valkey", "api", password=secrets.token_hex(16)) == "refused"


def test_the_gateway_health_listener_is_not_reachable_from_the_network(
    stack: Stack, credentials: Path
) -> None:
    result = stack.docker(
        "run",
        "--rm",
        "--network",
        f"{stack.project}_internal",
        "--read-only",
        "--entrypoint",
        "python",
        "datalab/api:dev",
        "-c",
        "import socket\ntry:\n    socket.create_connection(('gateway', 8081), timeout=5)\n"
        "    print('reachable')\nexcept OSError:\n    print('closed')",
        check=False,
    )
    assert result.stdout.strip() == "closed"
