# SPDX-License-Identifier: AGPL-3.0-or-later
"""Accounts at the bundled identity server (#57, decision 15)."""

import json
from typing import Any

import httpx
import pytest
from datalab_api.auth.accounts import (
    ADMIN_CLIENT_ID,
    AccountExistsError,
    AccountsUnavailableError,
    BundledAccounts,
    temporary_password,
)
from datalab_common.config import SecretValue

pytestmark = pytest.mark.anyio
PLANTED = "client-secret-value"
BASE = "https://keycloak:8443/auth"


def server(answers: dict[tuple[str, str], httpx.Response], seen: list[httpx.Request]) -> Any:
    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("/openid-connect/token"):
            return httpx.Response(200, json={"access_token": "t"})
        return answers[(request.method, request.url.path)]

    return httpx.MockTransport(handle)


def accounts(transport: Any) -> BundledAccounts:
    return BundledAccounts(httpx.AsyncClient(transport=transport), SecretValue(PLANTED), BASE)


@pytest.mark.req("FR-WS-020")
async def test_an_account_is_created_with_a_temporary_password() -> None:
    seen: list[httpx.Request] = []
    location = f"{BASE}/admin/realms/datalab/users/4f1c"
    found = accounts(
        server(
            {
                ("POST", "/auth/admin/realms/datalab/users"): httpx.Response(
                    201, headers={"location": location}
                )
            },
            seen,
        )
    )
    assert await found.create("ann@example.org", "Ann", "p4ssword-temporary") == "4f1c"
    token, created = seen
    form = dict(item.split("=", 1) for item in token.content.decode().split("&"))
    assert form["grant_type"] == "client_credentials"
    assert form["client_id"] == ADMIN_CLIENT_ID
    assert created.headers["authorization"] == "Bearer t"
    body = json.loads(created.content)
    assert body["email"] == "ann@example.org"
    assert body["credentials"] == [
        {"type": "password", "value": "p4ssword-temporary", "temporary": True}
    ]
    assert PLANTED not in repr(found)


async def test_a_known_email_and_an_unreachable_server_are_told_apart() -> None:
    seen: list[httpx.Request] = []
    known = accounts(
        server({("POST", "/auth/admin/realms/datalab/users"): httpx.Response(409)}, seen)
    )
    with pytest.raises(AccountExistsError):
        await known.create("ann@example.org", "Ann", "x" * 24)

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot reach, body {request.content!r}")

    unreachable = accounts(httpx.MockTransport(down))
    with pytest.raises(AccountsUnavailableError) as raised:
        await unreachable.create("ann@example.org", "Ann", "secret-temporary-1")
    # The error keeps the kind of failure only, never what was sent.
    assert "secret-temporary-1" not in str(raised.value)
    assert PLANTED not in str(raised.value)


async def test_an_account_is_removed_and_a_missing_one_is_already_gone() -> None:
    seen: list[httpx.Request] = []
    path = "/auth/admin/realms/datalab/users/4f1c"
    await accounts(server({("DELETE", path): httpx.Response(204)}, seen)).remove("4f1c")
    await accounts(server({("DELETE", path): httpx.Response(404)}, seen)).remove("4f1c")
    with pytest.raises(AccountsUnavailableError):
        await accounts(server({("DELETE", path): httpx.Response(500)}, seen)).remove("4f1c")


def test_a_temporary_password_is_long_and_random() -> None:
    drawn = {temporary_password() for _ in range(50)}
    assert len(drawn) == 50
    assert all(len(value) == 24 for value in drawn)


@pytest.mark.parametrize(
    "token",
    [httpx.Response(401), httpx.Response(200, json={"token_type": "Bearer"})],
    ids=["refused", "no token"],
)
async def test_a_client_the_identity_server_refuses_is_unavailable(token: httpx.Response) -> None:
    found = accounts(httpx.MockTransport(lambda request: token))
    with pytest.raises(AccountsUnavailableError):
        await found.create("ann@example.org", "Ann", "x" * 24)


async def test_a_creation_without_its_location_is_unavailable() -> None:
    seen: list[httpx.Request] = []
    path = "/auth/admin/realms/datalab/users"
    found = accounts(server({("POST", path): httpx.Response(500)}, seen))
    with pytest.raises(AccountsUnavailableError):
        await found.create("ann@example.org", "Ann", "x" * 24)
