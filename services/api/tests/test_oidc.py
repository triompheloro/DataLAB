# SPDX-License-Identifier: AGPL-3.0-or-later
"""The OpenID Connect client's refusals of what an issuer may answer (WP-M1-07)."""

import json
from datetime import UTC, datetime
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from datalab_api.auth import setup
from datalab_api.auth.oidc import Provider, SignInError, display_name, groups
from datalab_api.settings import ApiSettings
from datalab_common import config
from datalab_common.clock import ManualClock
from datalab_common.config import SecretValue

pytestmark = [pytest.mark.anyio, pytest.mark.req("FR-WS-001")]

ISSUER = "https://sso.example/realms/company"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
NOW = 1_800_000_000.0


def document(**changes: object) -> dict[str, object]:
    found: dict[str, object] = {
        "issuer": ISSUER,
        "authorization_endpoint": f"{ISSUER}/auth",
        "token_endpoint": f"{ISSUER}/token",
        "jwks_uri": f"{ISSUER}/certs",
    }
    found.update(changes)
    return found


def keys() -> dict[str, Any]:
    public = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key()))
    return {"keys": [{**public, "kid": "k", "alg": "RS256"}]}


def provider(answer: Callable[[httpx.Request], httpx.Response], now: float = NOW) -> Provider:
    return Provider(
        issuer=ISSUER,
        discovery=f"{ISSUER}/.well-known/openid-configuration",
        client_id="datalab",
        client_secret=SecretValue("s"),
        redirect_uri="https://datalab.example/api/v1/auth/callback",
        groups_claim="groups",
        http=httpx.AsyncClient(transport=httpx.MockTransport(answer)),
        now=lambda: now,
    )


def issuer(
    discovery: object = None, certs: object = None, token: httpx.Response | None = None
) -> Callable[[httpx.Request], httpx.Response]:
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("openid-configuration"):
            return httpx.Response(200, json=document() if discovery is None else discovery)
        if request.url.path.endswith("certs"):
            return httpx.Response(200, json=keys() if certs is None else certs)
        return token or httpx.Response(200, json={"id_token": "x"})

    return answer


def signed(**claims: object) -> str:
    body: dict[str, object] = {
        "iss": ISSUER,
        "aud": "datalab",
        "sub": "s",
        "email": "a@b.c",
        "nonce": "n",
    }
    body |= {"iat": int(NOW), "exp": int(NOW) + 300}
    body |= claims
    return jwt.encode(
        {k: v for k, v in body.items() if v is not None},
        KEY,
        algorithm="RS256",
        headers={"kid": "k"},
    )


@pytest.mark.parametrize(
    "discovery",
    [
        document(issuer="https://another.example"),
        document(token_endpoint="http://sso.example/token"),  # noqa: S106 - an address
        document(jwks_uri=None),
        ["not", "an", "object"],
    ],
    ids=["another issuer", "plain http", "no key set", "not an object"],
)
async def test_a_discovery_document_that_does_not_fit_is_refused(discovery: object) -> None:
    with pytest.raises(SignInError, match="provider"):
        await provider(issuer(discovery=discovery)).endpoints()


async def test_an_issuer_that_answers_with_an_error_or_no_json_is_refused() -> None:
    for answer in (httpx.Response(500), httpx.Response(200, content=b"<html>")):
        with pytest.raises(SignInError, match="provider"):
            await provider(lambda request, answer=answer: answer).endpoints()  # type: ignore[misc]
    oversized = httpx.Response(200, content=b'{"a": "' + b"x" * 1_000_001 + b'"}')
    with pytest.raises(SignInError, match="provider"):
        await provider(lambda request: oversized).endpoints()


async def test_the_discovery_document_is_kept_for_an_hour() -> None:
    calls: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(200, json=document())

    moment = [NOW]
    found = Provider(
        issuer=ISSUER,
        discovery=f"{ISSUER}/.well-known/openid-configuration",
        client_id="datalab",
        client_secret=SecretValue("s"),
        redirect_uri="https://datalab.example/cb",
        groups_claim="groups",
        http=httpx.AsyncClient(transport=httpx.MockTransport(answer)),
        now=lambda: moment[0],
    )
    await found.endpoints()
    await found.endpoints()
    moment[0] += 3600
    await found.endpoints()
    assert len(calls) == 2


async def test_re_authentication_asks_for_a_new_sign_in() -> None:
    address = await provider(issuer()).authorization_url(
        state="s", nonce="n", challenge="c", fresh=True
    )
    assert "prompt=login" in address
    assert "max_age=0" in address


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(400, json={"error": "invalid_grant"}),
        httpx.Response(200, content=b"not json"),
        httpx.Response(200, json=["a list"]),
        httpx.Response(200, json={"access_token": "only"}),
    ],
    ids=["refused", "not json", "not an object", "no identity token"],
)
async def test_a_token_answer_without_an_identity_token_is_refused(answer: httpx.Response) -> None:
    with pytest.raises(SignInError, match="code"):
        await provider(issuer(token=answer)).exchange("code", "verifier")


async def test_a_token_endpoint_that_does_not_answer_is_refused() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("token"):
            raise httpx.ConnectError("down")
        return httpx.Response(200, json=document())

    with pytest.raises(SignInError, match="provider"):
        await provider(answer).exchange("code", "verifier")


async def test_an_unreadable_key_set_is_refused() -> None:
    with pytest.raises(SignInError, match="provider"):
        await provider(issuer(certs={"keys": "not a list"})).identity(signed(), "n")


@pytest.mark.parametrize(
    "claims",
    [
        {"iat": int(NOW) + 3600},
        {"exp": "tomorrow"},
        {"nbf": int(NOW) + 3600},
        {"nbf": "later"},
        {"nonce": 42},
        {"email": "not-an-email"},
    ],
    ids=[
        "issued in the future",
        "expiry not a number",
        "not yet valid",
        "bad not-before",
        "nonce not text",
        "email without @",
    ],
)
async def test_a_token_with_wrong_times_or_values_is_refused(claims: dict[str, object]) -> None:
    with pytest.raises(SignInError, match="token"):
        await provider(issuer()).identity(signed(**claims), "n")


async def test_a_malformed_token_is_refused() -> None:
    with pytest.raises(SignInError, match="token"):
        await provider(issuer()).identity("not.a.token", "n")


async def test_a_valid_token_gives_its_identity() -> None:
    found = await provider(issuer()).identity(signed(nbf=int(NOW), groups=["/a", "b"]), "n")
    assert (found.subject, found.email, found.groups, found.session_id) == (
        "s",
        "a@b.c",
        ("a", "b"),
        None,
    )


def test_group_names_and_display_names_are_cleaned() -> None:
    assert groups(["/x", "x", "", " y ", 3, "z" * 256]) == ("x", "y")
    assert groups("not a list") == ()
    assert display_name({"name": "  "}, "a@b.c") == "a@b.c"
    assert display_name({"given_name": "Ada"}, "a@b.c") == "Ada"


def test_the_bundled_issuer_is_reached_inside_the_internal_network(
    tmp_path: Path, clock: ManualClock
) -> None:
    (tmp_path / "tls").mkdir()
    authority = tmp_path / "tls" / "ca.pem"
    from datalab_common.testing import issue_certificates

    root = issue_certificates(tmp_path / "pki", ["api"])
    authority.write_bytes(root.read_bytes())
    settings = config.load(
        ApiSettings, {"DL_SECRETS_PATH": str(tmp_path), "DL_HOSTNAME": "datalab.example"}
    )
    http = setup.http_client(settings)
    found = setup.authentication(
        settings,
        database=None,  # type: ignore[arg-type]  # not used to build the configuration
        clock=clock,
        client_secret=SecretValue("s"),
        http=http,
    )
    assert found.provider.issuer == "https://datalab.example/auth/realms/datalab"
    assert (
        found.provider.discovery
        == "https://keycloak:8443/auth/realms/datalab/.well-known/openid-configuration"
    )
    assert found.provider.redirect_uri == "https://datalab.example/api/v1/auth/callback"
    assert (found.origin, found.method) == ("https://datalab.example", "local")
    external = config.load(
        ApiSettings,
        {
            "DL_HOSTNAME": "datalab.example",
            "DL_AUTH_BUNDLED_IDP": "false",
            "DL_OIDC_ISSUER": ISSUER + "/",
            "DL_SESSION_IDLE_MINUTES": "30",
            "DL_SESSION_MAX_HOURS": "12",
        },
    )
    other = setup.authentication(
        external,
        database=None,  # type: ignore[arg-type]  # not used to build the configuration
        clock=clock,
        client_secret=SecretValue("s"),
        http=setup.http_client(external),
    )
    assert other.provider.discovery == ISSUER + "/.well-known/openid-configuration"
    assert other.method == "federated"
    assert (other.lifetimes.idle.total_seconds(), other.lifetimes.maximum.total_seconds()) == (
        1800,
        43200,
    )


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("DL_HOSTNAME", "bad host"),
        ("DL_AUTH_BUNDLED_IDP", "yes"),
        ("DL_OIDC_ISSUER", "http://sso.example"),
        ("DL_OIDC_CLIENT_ID", "with space"),
        ("DL_SESSION_IDLE_MINUTES", "0"),
        ("DL_SESSION_MAX_HOURS", "lots"),
    ],
)
def test_invalid_authentication_settings_are_refused(name: str, value: str) -> None:
    with pytest.raises(config.ConfigurationError, match=name):
        config.load(ApiSettings, {name: value})


async def test_an_issuer_ending_with_a_slash_is_compared_exactly() -> None:
    slashed = ISSUER + "/"

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("openid-configuration"):
            return httpx.Response(200, json=document(issuer=slashed))
        return httpx.Response(200, json=keys())

    found = Provider(
        issuer=slashed,
        discovery=f"{ISSUER}/.well-known/openid-configuration",
        client_id="datalab",
        client_secret=SecretValue("s"),
        redirect_uri="https://datalab.example/cb",
        groups_claim="groups",
        http=httpx.AsyncClient(transport=httpx.MockTransport(answer)),
        now=lambda: NOW,
    )
    assert (await found.identity(signed(iss=slashed), "n")).subject == "s"
    # Without the slash, it is another issuer.
    with pytest.raises(SignInError, match="token"):
        await found.identity(signed(iss=ISSUER), "n")


def test_the_host_name_and_issuer_settings_are_normalised_as_browsers_and_tokens_need() -> None:
    loaded = config.load(
        ApiSettings, {"DL_HOSTNAME": "DataLab.Corp.Example", "DL_OIDC_ISSUER": ISSUER + "/"}
    )
    assert loaded.hostname == "datalab.corp.example"
    assert loaded.oidc_issuer == ISSUER + "/"
    # An issuer set beside the bundled server is another issuer: its users are federated.
    other = setup.authentication(
        loaded,
        database=None,  # type: ignore[arg-type]  # not used to build the configuration
        clock=ManualClock(datetime(2026, 1, 1, tzinfo=UTC)),
        client_secret=SecretValue("s"),
        http=setup.http_client(loaded),
    )
    assert (other.origin, other.method) == ("https://datalab.corp.example", "federated")
    assert other.provider.discovery == ISSUER + "/.well-known/openid-configuration"
