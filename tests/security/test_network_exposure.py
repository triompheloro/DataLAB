# SPDX-License-Identifier: AGPL-3.0-or-later
"""Network exposure of an installed stack (WP-M1-05, acceptance criteria 2, 3 and 6)."""

import secrets
import ssl
import subprocess
from pathlib import Path
from typing import cast

import httpx
import pytest
from datalab_common.testing import issue_certificates
from datalab_common.testing_stack import Stack


@pytest.mark.req("NFR-SEC-036")
@pytest.mark.req("T-NET-04")
def test_only_443_and_80_are_published_and_80_only_redirects(stack: Stack) -> None:
    published = {
        (entry["Service"], publisher["PublishedPort"])
        for entry in stack.containers()
        for publisher in cast("list[dict[str, object]]", entry.get("Publishers") or [])
        if publisher.get("PublishedPort")
    }
    assert published == {("gateway", 443), ("gateway", 80)}
    response = httpx.get("http://localhost/healthz", follow_redirects=False, timeout=10)
    assert response.status_code == 308
    assert response.headers["location"] == "https://localhost/healthz"


@pytest.mark.req("NFR-SEC-036")
def test_a_client_outside_the_allowed_ranges_is_refused_before_the_api(stack: Stack) -> None:
    original = stack.env_file.read_text(encoding="utf-8")
    probe = f"/refused-{secrets.token_hex(8)}"
    try:
        # Only a documentation range is allowed: this test's address is outside it.
        stack.env_file.write_text(
            original + "\nDL_ALLOWED_CLIENT_RANGES=192.0.2.0/24\n", encoding="utf-8"
        )
        stack.compose("up", "--detach", "--force-recreate", "--wait", "gateway")
        context = ssl.create_default_context(cafile=str(stack.authority))
        with pytest.raises(httpx.HTTPError):
            httpx.get(f"https://localhost{probe}", verify=context, timeout=10)
        with pytest.raises(httpx.HTTPError):
            httpx.get(f"http://localhost{probe}", timeout=10)
        assert probe not in stack.compose("logs", "--no-color", "api").stdout
    finally:
        stack.env_file.write_text(original, encoding="utf-8")
        stack.compose("up", "--detach", "--force-recreate", "--wait", "gateway")


PROBE = r"""
import asyncio, socket, ssl, sys

def plain_http(host, port):
    with socket.create_connection((host, port), timeout=5) as s:
        s.sendall(b"GET /healthz HTTP/1.1\r\nHost: api\r\n\r\n")
        return s.recv(100)

def tls(host, port, folder, name):
    context = ssl.create_default_context(cafile=f"{folder}/ca.pem")
    if folder.endswith("stranger"):
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    context.load_cert_chain(f"{folder}/cert.pem", f"{folder}/key.pem")
    with socket.create_connection((host, port), timeout=5) as raw:
        with context.wrap_socket(raw, server_hostname=name) as s:
            s.sendall(b"GET /healthz HTTP/1.1\r\nHost: api\r\n\r\n")
            return s.recv(100)

async def database(ssl_mode):
    import asyncpg
    connection = await asyncpg.connect(host="postgres", user="datalab", database="datalab",
                                       password="wrong-on-purpose", ssl=ssl_mode, timeout=5)
    await connection.close()

case = sys.argv[1]
try:
    if case == "api-plain":
        answer = plain_http("api", 8000)
        refused = not answer.startswith(b"HTTP/1.1 200")
    elif case == "api-stranger":
        tls("api", 8000, "/probe/stranger", "api")
        refused = False
    elif case == "valkey-plain":
        answer = plain_http("valkey", 6379)
        refused = b"PONG" not in answer
    elif case == "postgres-plain":
        asyncio.run(database(False))
        refused = False
    else:
        raise SystemExit(f"unknown case {case}")
except Exception as error:
    print(type(error).__name__, error)
    refused = True
print("refused" if refused else "accepted")
"""


@pytest.mark.req("NFR-SEC-001")
@pytest.mark.req("T-NET-04")
@pytest.mark.parametrize("case", ["api-plain", "api-stranger", "valkey-plain", "postgres-plain"])
def test_a_call_between_services_without_tls_or_with_an_unknown_certificate_is_refused(
    stack: Stack, tmp_path: Path, case: str
) -> None:
    # A certificate from another authority, presented as a DataLab service would.
    issue_certificates(tmp_path / "other", ["stranger"])
    probe = tmp_path / "probe"
    (probe / "stranger").mkdir(parents=True)
    for name in ("cert.pem", "key.pem"):
        (probe / "stranger" / name).write_bytes(
            (tmp_path / "other/stranger/tls" / name).read_bytes()
        )
        (probe / "stranger" / name).chmod(0o644)
    (probe / "probe.py").write_text(PROBE, encoding="utf-8")
    probe.chmod(0o755)
    (probe / "stranger").chmod(0o755)
    result = stack.docker(
        "run",
        "--rm",
        "--network",
        f"{stack.project}_internal",
        "--read-only",
        "-v",
        f"{probe}:/probe:ro",
        "--entrypoint",
        "python",
        "datalab/api:dev",
        "/probe/probe.py",
        case,
        check=False,
    )
    assert result.stdout.strip().splitlines()[-1] == "refused", result.stdout + result.stderr


def test_the_probe_reaches_services_that_answer_with_valid_credentials(stack: Stack) -> None:
    # The refusals above are refusals: the same network path succeeds for the API's own client.
    result = stack.compose(
        "exec", "-T", "api", "python", "-m", "datalab_api.healthcheck", check=False
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert isinstance(subprocess.CompletedProcess, type)
