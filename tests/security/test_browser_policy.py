# SPDX-License-Identifier: AGPL-3.0-or-later
"""The browser policy of the gateway (WP-M1-14 part a, acceptance criterion 1; NFR-SEC-006;
application-security.md, "Browser"; #70, decisions 3 to 6).

Every response the gateway gives carries the specified headers, whatever answered it: the API,
the gateway itself, an error, or the bundled identity server.
"""

import ssl
import uuid
from collections.abc import Callable, Iterator

import httpx
import pytest
from datalab_common.testing_stack import Stack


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


def https(stack: Stack, path: str) -> httpx.Response:
    return send(stack, "GET", path)


POLICY = (
    "default-src 'none'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self'; "
    "img-src 'self' data: blob:; font-src 'self'; connect-src 'self'; worker-src 'self' blob:; "
    "frame-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)
# The identity server's own pages need inline scripts (#70, decision 6): the realm's policy.
IDENTITY_POLICY = (
    "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; "
    "form-action 'self'"
)
HEADERS = {
    "strict-transport-security": "max-age=31536000",
    "x-content-type-options": "nosniff",
    "referrer-policy": "same-origin",
    "cross-origin-opener-policy": "same-origin",
    "cross-origin-resource-policy": "same-origin",
    "permissions-policy": "camera=(), microphone=(), geolocation=()",
}
# A source is the deployment itself, or a scheme it serves itself (data:, blob:).
SOURCES = {"'self'", "'none'", "'wasm-unsafe-eval'", "data:", "blob:", "'unsafe-inline'"}


def sources(policy: str) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for directive in policy.split(";"):
        name, *values = directive.split()
        found[name] = values
    return found


def send(stack: Stack, method: str, path: str, **options: object) -> httpx.Response:
    context = ssl.create_default_context(cafile=str(stack.authority))
    with httpx.Client(verify=context, timeout=10, base_url="https://localhost") as client:
        return client.request(method, path, **options)  # type: ignore[arg-type]


@pytest.mark.req("NFR-SEC-006")
@pytest.mark.req("T-NET-02")
@pytest.mark.req("T-NET-08")
@pytest.mark.parametrize(
    ("method", "path", "options"),
    [
        ("GET", "/healthz", {}),
        ("GET", "/api/v1/me", {}),
        ("GET", "/no-such-page", {}),
        ("POST", "/api/v1/workspaces", {"content": b"{" * 10}),
        ("POST", "/api/v1/workspaces", {"content": b"x" * (1024 * 1024 + 1)}),
    ],
)
def test_every_response_carries_the_headers_and_the_policy(
    stack: Stack, method: str, path: str, options: dict[str, object]
) -> None:
    answer = send(stack, method, path, **options)
    for name, value in HEADERS.items():
        assert answer.headers.get(name) == value, (path, name)
    assert answer.headers.get("content-security-policy") == POLICY, path
    assert "content-security-policy-report-only" not in answer.headers


@pytest.mark.req("NFR-SEC-006")
@pytest.mark.req("T-NET-02")
def test_the_identity_servers_pages_carry_the_realms_policy(stack: Stack) -> None:
    answer = https(stack, "/auth/realms/datalab/account")
    for name, value in HEADERS.items():
        assert answer.headers.get(name) == value, name
    assert answer.headers.get_list("content-security-policy") == [IDENTITY_POLICY]


@pytest.mark.req("NFR-SEC-006")
@pytest.mark.req("FR-WS-082")
def test_no_policy_names_another_origin_and_the_application_allows_no_inline_code() -> None:
    for policy in (POLICY, IDENTITY_POLICY):
        for name, values in sources(policy).items():
            assert set(values) <= SOURCES, name
    assert "'unsafe-inline'" not in POLICY
    assert "'unsafe-eval'" not in POLICY + IDENTITY_POLICY


@pytest.mark.req("NFR-SEC-006")
def test_report_only_sends_the_same_policy_without_enforcing_it(
    stack: Stack, gateway_with: Callable[..., None]
) -> None:
    gateway_with("DL_CSP_REPORT_ONLY=on")
    answer = https(stack, "/no-such-page")
    assert "content-security-policy" not in answer.headers
    assert answer.headers.get("content-security-policy-report-only") == POLICY
    logs = stack.compose("logs", "--no-color", "gateway").stdout
    assert "DL_CSP_REPORT_ONLY is on" in logs


@pytest.mark.req("NFR-SEC-008")
@pytest.mark.req("T-NET-06")
@pytest.mark.parametrize(
    ("language", "title"),
    [
        ("fr-FR,fr;q=0.9,en;q=0.5", "La requête est trop volumineuse"),
        (None, "The request is too large"),
    ],
)
def test_a_body_over_one_megabyte_is_refused_by_the_gateway_as_a_problem(
    stack: Stack, language: str | None, title: str
) -> None:
    headers = {"content-type": "application/json"}
    if language is not None:
        headers["accept-language"] = language
    answer = send(
        stack, "POST", "/api/v1/workspaces", content=b" " * (1024 * 1024 + 1), headers=headers
    )
    assert answer.status_code == 413
    assert answer.headers["content-type"] == "application/problem+json"
    problem = answer.json()
    assert (problem["code"], problem["status"], problem["title"]) == (
        "payload_too_large",
        413,
        title,
    )
    assert uuid.UUID(problem["reference"])


@pytest.mark.req("NFR-SEC-006")
@pytest.mark.req("T-NET-02")
def test_the_gateways_own_answer_when_the_api_is_down_carries_the_policy(stack: Stack) -> None:
    stack.compose("stop", "api")
    try:
        answer = https(stack, "/api/v1/me")
    finally:
        stack.compose("up", "--detach", "--wait", "api")
    assert answer.status_code == 503
    assert answer.headers["content-type"] == "application/problem+json"
    assert answer.json()["code"] == "service_unavailable"
    for name, value in HEADERS.items():
        assert answer.headers.get(name) == value, name
    assert answer.headers.get("content-security-policy") == POLICY
    assert "server" not in answer.headers


@pytest.mark.req("NFR-SEC-006")
def test_the_redirect_from_port_80_carries_the_headers(stack: Stack) -> None:
    with httpx.Client(timeout=10) as client:
        answer = client.get("http://localhost/x")
    assert answer.status_code == 308
    assert answer.headers["x-content-type-options"] == "nosniff"
    assert answer.headers.get("content-security-policy") == POLICY
