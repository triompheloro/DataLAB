# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sign-in, sessions and request forgery protection (WP-M1-07; authentication.md, "Sessions").

Core area. The API runs against a fake issuer that has its own signing key, its own key set and
its own token endpoint, so that each refusal can be produced on purpose. The full sign-in through
the bundled identity server is `test_sign_in_through_the_identity_server`.
"""

import base64
import hashlib
import json
import uuid
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from datetime import timedelta
from http.cookies import SimpleCookie
from pathlib import Path
from typing import Any, Final
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from datalab_api.app import build
from datalab_api.auth import sessions
from datalab_api.auth.oidc import Provider
from datalab_api.auth.routes import Authentication, safe_return
from datalab_api.db import encryption, migrate, tables
from datalab_api.settings import ApiSettings
from datalab_common import config, envelope
from datalab_common.clock import ManualClock
from datalab_common.config import SecretValue
from datalab_common.testing import write_master_key
from datalab_common.testing_postgres import ScratchDatabase
from sqlalchemy import insert, select, update
from sqlalchemy.exc import IntegrityError

pytestmark = [pytest.mark.anyio, pytest.mark.req("FR-WS-001"), pytest.mark.req("FR-WS-005")]

ORIGIN: Final = "https://datalab.example"
ISSUER: Final = "https://sso.example/realms/company"
CLIENT_ID: Final = "datalab"
CALLBACK: Final = f"{ORIGIN}/api/v1/auth/callback"
END_SESSION: Final = f"{ISSUER}/protocol/openid-connect/logout"


def private_key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@dataclass
class Issuer:
    """A fake OpenID Connect issuer: discovery, key set, and a token endpoint that answers each
    code once with the identity token the test chose."""

    clock: ManualClock
    key: rsa.RSAPrivateKey = field(default_factory=private_key)
    key_id: str = "key-1"
    claims: dict[str, Any] = field(default_factory=dict)
    header: dict[str, Any] = field(default_factory=dict)
    signing_key: rsa.RSAPrivateKey | bytes | None = None
    algorithm: str = "RS256"
    used: set[str] = field(default_factory=set)
    exchanges: list[dict[str, str]] = field(default_factory=list)
    nonces: dict[str, str] = field(default_factory=dict)
    # Whether discovery names an end-session endpoint (authentication.md, "Sign-out (#89)").
    end_session: bool = True
    issued: list[str] = field(default_factory=list)

    def shared_secret(self) -> None:
        """Sign with a shared secret, as an attacker who knows only public material might."""
        self.algorithm = "HS256"
        self.signing_key = b"k" * 32

    def jwks(self) -> dict[str, Any]:
        public = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key()))
        return {"keys": [{**public, "kid": self.key_id, "alg": "RS256", "use": "sig"}]}

    def token(self, nonce: str) -> str:
        now = int(self.clock.now().timestamp())
        claims = {
            "iss": ISSUER,
            "aud": CLIENT_ID,
            "azp": CLIENT_ID,
            "sub": "subject-1",
            "email": "ada@example.org",
            "name": "Ada Lovelace",
            "iat": now,
            "exp": now + 300,
            "auth_time": now,
            "nonce": nonce,
            "sid": "idp-session-1",
            **self.claims,
        }
        claims = {name: value for name, value in claims.items() if value is not None}
        return jwt.encode(
            claims,
            self.signing_key if self.signing_key is not None else self.key,
            algorithm=self.algorithm,
            headers={"kid": self.key_id, **self.header},
        )

    def handle(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/.well-known/openid-configuration"):
            return httpx.Response(
                200,
                json={
                    "issuer": ISSUER,
                    "authorization_endpoint": f"{ISSUER}/protocol/openid-connect/auth",
                    "token_endpoint": f"{ISSUER}/protocol/openid-connect/token",
                    "jwks_uri": f"{ISSUER}/protocol/openid-connect/certs",
                    **({"end_session_endpoint": END_SESSION} if self.end_session else {}),
                },
            )
        if request.url.path.endswith("/certs"):
            return httpx.Response(200, json=self.jwks())
        form = {name: values[0] for name, values in parse_qs(request.content.decode()).items()}
        self.exchanges.append(form)
        code = form.get("code", "")
        expected = base64.b64encode(f"{CLIENT_ID}:client-secret".encode()).decode()
        if (
            code in self.used
            or code not in self.nonces
            or request.headers["authorization"] != f"Basic {expected}"
        ):
            return httpx.Response(400, json={"error": "invalid_grant"})
        self.used.add(code)
        self.issued.append(self.token(self.nonces[code]))
        return httpx.Response(200, json={"id_token": self.issued[-1]})


@pytest.fixture
async def migrated(database: ScratchDatabase) -> ScratchDatabase:
    await migrate.upgrade(database.engine)
    return database


@pytest.fixture
def issuer(clock: ManualClock) -> Issuer:
    return Issuer(clock)


@dataclass
class Site:
    """The API service as a browser on its public address sees it."""

    client: httpx.AsyncClient
    issuer: Issuer
    database: ScratchDatabase
    clock: ManualClock
    transport: httpx.ASGITransport
    masters: envelope.MasterKeys

    def browser(self) -> Site:
        """Another browser on the same site, with cookies of its own."""
        return Site(
            httpx.AsyncClient(transport=self.transport, base_url=ORIGIN),
            self.issuer,
            self.database,
            self.clock,
            self.transport,
            self.masters,
        )

    async def start(self, return_to: str | None = None) -> tuple[str, dict[str, str]]:
        """Begin a sign-in; the state and the query sent to the identity server."""
        answer = await self.client.get(
            "/api/v1/auth/start", params={"return_to": return_to} if return_to else {}
        )
        assert answer.status_code == 302, answer.text
        query = {
            name: values[0]
            for name, values in parse_qs(urlsplit(answer.headers["location"]).query).items()
        }
        return query["state"], query

    async def sign_in(self, return_to: str | None = None, **claims: Any) -> httpx.Response:
        """A whole sign-in: the identity server is asked, the user signs in there, and the
        browser comes back with a code."""
        self.issuer.claims = claims
        state, query = await self.start(return_to)
        code = f"code-{uuid.uuid4()}"
        self.issuer.nonces[code] = query["nonce"]
        return await self.client.get("/api/v1/auth/callback", params={"code": code, "state": state})

    async def rows(self, table: Any) -> list[Any]:
        async with self.database.transaction() as connection:
            return list((await connection.execute(select(table))).all())

    def changing(self, **headers: str) -> dict[str, str]:
        """The headers of a state-changing request from the application's own page."""
        token = self.client.cookies.get(sessions.COOKIE) or ""
        return {"Origin": ORIGIN, sessions.CSRF_HEADER: sessions.csrf_token(token), **headers}


@pytest.fixture
async def site(
    migrated: ScratchDatabase, issuer: Issuer, clock: ManualClock, tmp_path: Path
) -> AsyncIterator[Site]:
    settings = config.load(
        ApiSettings,
        {"DL_STORAGE_PATH": str(tmp_path / "storage"), "DL_HOSTNAME": "datalab.example"},
    )
    http = httpx.AsyncClient(transport=httpx.MockTransport(issuer.handle))
    provider = Provider(
        issuer=ISSUER,
        discovery=f"{ISSUER}/.well-known/openid-configuration",
        client_id=CLIENT_ID,
        client_secret=SecretValue("client-secret"),
        redirect_uri=CALLBACK,
        groups_claim="groups",
        http=http,
        now=lambda: clock.now().timestamp(),
    )
    authentication = Authentication(
        database=migrated.runtime(),
        provider=provider,
        clock=clock,
        lifetimes=sessions.Lifetimes(idle=timedelta(hours=8), maximum=timedelta(days=7)),
        origin=ORIGIN,
        method="federated",
    )
    write_master_key(tmp_path / "secrets")
    masters = envelope.MasterKeys.load(tmp_path / "secrets" / envelope.MASTER_FOLDER)
    app = build(
        settings, migrated.runtime(), clock=clock, authentication=authentication, masters=masters
    )
    transport = httpx.ASGITransport(app=app, client=("203.0.113.7", 50000))
    async with httpx.AsyncClient(transport=transport, base_url=ORIGIN) as client:
        yield Site(client, issuer, migrated, clock, transport, masters)
    await http.aclose()


def set_cookies(answer: httpx.Response) -> dict[str, SimpleCookie]:
    found = {}
    for header in answer.headers.get_list("set-cookie"):
        cookie: SimpleCookie = SimpleCookie()
        cookie.load(header)
        for name in cookie:
            found[name] = cookie
    return found


async def failures(site: Site) -> list[dict[str, Any]]:
    events = await site.rows(tables.audit_event)
    return [row.details for row in events if row.event == "auth.sign_in_failed"]


# --- Starting -----------------------------------------------------------------------------


async def test_start_sends_the_browser_to_the_issuer_with_state_nonce_and_pkce(site: Site) -> None:
    answer = await site.client.get("/api/v1/auth/start")
    address = urlsplit(answer.headers["location"])
    query = {name: values[0] for name, values in parse_qs(address.query).items()}
    assert (
        f"{address.scheme}://{address.netloc}{address.path}"
        == f"{ISSUER}/protocol/openid-connect/auth"
    )
    assert query["client_id"] == CLIENT_ID
    assert query["redirect_uri"] == CALLBACK
    assert query["response_type"] == "code"
    assert query["code_challenge_method"] == "S256"
    assert len(query["state"]) >= 43 and len(query["nonce"]) >= 43
    cookie = set_cookies(answer)["__Host-dl_sign_in"]["__Host-dl_sign_in"]
    assert cookie.value == query["state"]
    assert (cookie["secure"], cookie["httponly"], cookie["samesite"], cookie["path"]) == (
        True,
        True,
        "lax",
        "/",
    )
    kept = await site.rows(tables.sign_in_request)
    assert [row.state_hash for row in kept] == [hashlib.sha256(query["state"].encode()).digest()]
    # The challenge is that of the kept verifier.
    verifier = kept[0].code_verifier
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=")
    assert query["code_challenge"] == challenge.decode()


# --- Criterion 1: a sign-in creates one session and one user; a second reuses the user ------


async def test_a_sign_in_creates_a_session_and_a_user_and_a_second_reuses_the_user(
    site: Site,
) -> None:
    first = await site.sign_in()
    assert first.status_code == 302, first.text
    assert first.headers["location"] == "/"
    first_token = site.client.cookies.get(sessions.COOKIE)
    second = await site.sign_in()
    assert second.status_code == 302
    second_token = site.client.cookies.get(sessions.COOKIE)
    users = await site.rows(tables.user)
    assert [(row.subject, row.email, row.display_name, row.origin) for row in users] == [
        ("subject-1", "ada@example.org", "Ada Lovelace", "federated")
    ]
    opened = await site.rows(tables.session)
    assert len(opened) == 2
    assert {row.token_hash for row in opened} == {
        sessions.digest(first_token or ""),
        sessions.digest(second_token or ""),
    }
    assert {str(row.address) for row in opened} == {"203.0.113.7"}
    assert {row.idp_session_id for row in opened} == {"idp-session-1"}
    # The code was exchanged with the verifier of its own sign-in request.
    assert all(exchange["code_verifier"] for exchange in site.issuer.exchanges)
    assert all(exchange["redirect_uri"] == CALLBACK for exchange in site.issuer.exchanges)
    events = [row.event for row in await site.rows(tables.audit_event)]
    assert events.count("auth.sign_in") == 2
    assert events.count("user.created") == 1


@pytest.mark.req("FR-WS-024")
async def test_the_personal_workspace_comes_with_the_account(site: Site) -> None:
    await site.sign_in()
    await site.sign_in()
    spaces = await site.rows(tables.workspace)
    members = await site.rows(tables.workspace_member)
    (user,) = await site.rows(tables.user)
    assert [(row.name, row.is_personal) for row in spaces] == [("Ada Lovelace", True)]
    assert [(row.principal_id, row.principal_type, row.role) for row in members] == [
        (user.id, "user", "administrator")
    ]


async def test_the_session_is_opened_only_from_the_token_never_the_request(site: Site) -> None:
    await site.sign_in(email="ADA@Example.org", name=None, given_name="Ada", family_name="L.")
    (user,) = await site.rows(tables.user)
    assert (user.email, user.display_name) == ("ADA@Example.org", "Ada L.")


# --- Criterion 3: the cookie's attributes; its value changes at sign-in --------------------


async def test_the_session_cookie_has_exactly_the_specified_attributes(site: Site) -> None:
    answer = await site.sign_in()
    cookies = set_cookies(answer)
    cookie = cookies[sessions.COOKIE][sessions.COOKIE]
    assert (cookie["secure"], cookie["httponly"], cookie["samesite"], cookie["path"]) == (
        True,
        True,
        "lax",
        "/",
    )
    assert cookie["domain"] == ""
    assert len(base64.urlsafe_b64decode(cookie.value + "=")) == 32
    readable = cookies[sessions.CSRF_COOKIE][sessions.CSRF_COOKIE]
    assert (readable["secure"], readable["httponly"], readable["path"]) == (True, "", "/")
    assert readable.value == sessions.csrf_token(cookie.value)
    assert readable.value != cookie.value
    # The sign-in request's cookie is removed.
    assert cookies["__Host-dl_sign_in"]["__Host-dl_sign_in"]["max-age"] == "0"
    first = cookie.value
    again = set_cookies(await site.sign_in())[sessions.COOKIE][sessions.COOKIE].value
    assert again != first


# --- Criterion 2: refusals open no session -------------------------------------------------


async def refused(site: Site, answer: httpx.Response, reason: str) -> None:
    assert answer.status_code == 401, answer.text
    assert sessions.COOKIE not in set_cookies(answer)
    assert await site.rows(tables.session) == []
    assert (await failures(site))[-1] == {"method": "federated", "reason": reason}


async def test_a_wrong_or_missing_state_is_refused(site: Site) -> None:
    state, query = await site.start()
    code = "code-x"
    site.issuer.nonces[code] = query["nonce"]
    answer = await site.client.get("/api/v1/auth/callback", params={"code": code, "state": "other"})
    await refused(site, answer, "state")
    site.client.cookies.delete("__Host-dl_sign_in")
    answer = await site.client.get("/api/v1/auth/callback", params={"code": code, "state": state})
    await refused(site, answer, "state")


async def test_a_state_from_another_browser_is_refused(site: Site) -> None:
    """Sign-in forgery: a callback with a state this browser did not start."""
    state, query = await site.start()
    site.client.cookies.set(
        "__Host-dl_sign_in", "a-state-of-this-browser", domain="datalab.example"
    )
    site.issuer.nonces["code-y"] = query["nonce"]
    answer = await site.client.get(
        "/api/v1/auth/callback", params={"code": "code-y", "state": state}
    )
    await refused(site, answer, "state")


async def test_a_replayed_callback_is_refused(site: Site) -> None:
    state, query = await site.start()
    site.issuer.nonces["code-z"] = query["nonce"]
    cookie = site.client.cookies.get("__Host-dl_sign_in") or ""
    first = await site.client.get(
        "/api/v1/auth/callback", params={"code": "code-z", "state": state}
    )
    assert first.status_code == 302
    site.client.cookies.clear()
    site.client.cookies.set("__Host-dl_sign_in", cookie, domain="datalab.example")
    again = await site.client.get(
        "/api/v1/auth/callback", params={"code": "code-z", "state": state}
    )
    assert again.status_code == 401
    assert len(await site.rows(tables.session)) == 1
    assert (await failures(site))[-1]["reason"] == "state"


async def test_a_replayed_code_is_refused(site: Site) -> None:
    state, query = await site.start()
    site.issuer.nonces["code-used"] = query["nonce"]
    site.issuer.used.add("code-used")
    answer = await site.client.get(
        "/api/v1/auth/callback", params={"code": "code-used", "state": state}
    )
    await refused(site, answer, "code")


async def test_an_expired_sign_in_request_is_refused(site: Site) -> None:
    state, query = await site.start()
    site.issuer.nonces["code-late"] = query["nonce"]
    site.clock.advance(11 * 60)
    answer = await site.client.get(
        "/api/v1/auth/callback", params={"code": "code-late", "state": state}
    )
    await refused(site, answer, "state")


def other_key() -> rsa.RSAPrivateKey:
    return private_key()


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (lambda issuer: issuer.claims.update(nonce="another-nonce"), "token"),
        (lambda issuer: issuer.claims.update(aud="another-client"), "token"),
        (lambda issuer: issuer.claims.update(aud=[CLIENT_ID, "other"], azp="other"), "token"),
        (lambda issuer: issuer.claims.update(azp="another-client"), "token"),
        (lambda issuer: issuer.claims.update(iss="https://elsewhere.example"), "token"),
        (
            lambda issuer: issuer.claims.update(exp=int(issuer.clock.now().timestamp()) - 120),
            "token",
        ),
        (lambda issuer: issuer.claims.update(nonce=None), "token"),
        (lambda issuer: issuer.claims.update(sub=None), "token"),
        (lambda issuer: issuer.claims.update(email=None), "token"),
        (lambda issuer: setattr(issuer, "signing_key", other_key()), "token"),
        (lambda issuer: issuer.header.update(kid="unknown-key"), "token"),
        (lambda issuer: issuer.shared_secret(), "token"),
    ],
    ids=[
        "wrong nonce",
        "wrong audience",
        "several audiences, another party",
        "another authorised party",
        "wrong issuer",
        "expired",
        "no nonce",
        "no subject",
        "no email",
        "another signing key",
        "unknown key",
        "shared-secret algorithm",
    ],
)
async def test_an_identity_token_that_fails_a_check_is_refused(
    site: Site, change: Callable[[Issuer], object], reason: str
) -> None:
    state, query = await site.start()
    site.issuer.nonces["code-t"] = query["nonce"]
    change(site.issuer)
    answer = await site.client.get(
        "/api/v1/auth/callback", params={"code": "code-t", "state": state}
    )
    await refused(site, answer, reason)
    assert await site.rows(tables.user) == []


async def test_a_token_with_no_signature_is_refused(site: Site) -> None:
    state, query = await site.start()
    site.issuer.nonces["code-n"] = query["nonce"]
    original = site.issuer.token

    def unsigned(nonce: str) -> str:
        signed = original(nonce)
        _, payload, _ = signed.split(".")
        none = base64.urlsafe_b64encode(
            json.dumps({"alg": "none", "kid": "key-1"}).encode()
        ).rstrip(b"=")
        return f"{none.decode()}.{payload}."

    site.issuer.token = unsigned  # type: ignore[method-assign]  # the test's own issuer
    answer = await site.client.get(
        "/api/v1/auth/callback", params={"code": "code-n", "state": state}
    )
    await refused(site, answer, "token")


async def test_a_callback_without_a_code_is_refused(site: Site) -> None:
    state, _ = await site.start()
    answer = await site.client.get(
        "/api/v1/auth/callback", params={"state": state, "error": "access_denied"}
    )
    await refused(site, answer, "code")


# --- Criterion 9: the return address stays on this site ------------------------------------


@pytest.mark.parametrize(
    "path",
    [
        "https://evil.example/",
        "//evil.example/path",
        "/\\evil.example",
        "\\\\evil.example",
        "javascript:alert(1)",
        "/ok\r\nLocation: https://evil.example",
        "evil.example",
        "/" + "a" * 2001,
    ],
)
async def test_the_return_address_cannot_point_to_another_origin(site: Site, path: str) -> None:
    assert safe_return(path) == "/"
    if len(path) > 2000:  # longer than the query parameter accepts
        assert (
            await site.client.get("/api/v1/auth/start", params={"return_to": path})
        ).status_code == 400
        return
    answer = await site.sign_in(return_to=path)
    assert answer.headers["location"] == "/"


async def test_a_path_of_this_site_is_returned_to(site: Site) -> None:
    answer = await site.sign_in(return_to="/workspaces/42?tab=members#top")
    assert answer.headers["location"] == "/workspaces/42?tab=members#top"


# --- Criterion 4: idle time and maximum lifetime --------------------------------------------


async def test_a_session_unused_for_the_idle_time_is_refused(site: Site) -> None:
    await site.sign_in()
    site.clock.advance(7 * 3600)
    assert (
        await site.client.post("/api/v1/auth/logout", headers=site.changing())
    ).status_code == 200
    await site.sign_in()
    site.clock.advance(8 * 3600)
    assert (
        await site.client.post("/api/v1/auth/logout", headers=site.changing())
    ).status_code == 401


async def test_activity_keeps_a_session_alive_until_its_maximum_lifetime(site: Site) -> None:
    await site.sign_in()
    token = site.client.cookies.get(sessions.COOKIE) or ""
    lifetimes = sessions.Lifetimes(idle=timedelta(hours=8), maximum=timedelta(days=7))
    created = site.clock.now()
    while site.clock.now() + timedelta(hours=6) < created + timedelta(days=7):
        site.clock.advance(6 * 3600)
        async with site.database.runtime().transaction() as connection:
            alive = await sessions.current(
                connection, token, now=site.clock.now(), lifetimes=lifetimes
            )
        assert alive is not None
    site.clock.advance(6 * 3600)
    assert (
        await site.client.post("/api/v1/auth/logout", headers=site.changing())
    ).status_code == 401


# --- Criterion 5: request forgery -----------------------------------------------------------


@pytest.mark.req("T-NET-03")
@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Origin": ORIGIN},
        {sessions.CSRF_HEADER: "forged"},
        {"Origin": "https://evil.example", "csrf": "right"},
        {"Origin": "null", "csrf": "right"},
        {"csrf": "right"},
        {"Origin": ORIGIN, sessions.CSRF_HEADER: "forged"},
    ],
    ids=[
        "nothing",
        "origin only",
        "wrong token",
        "foreign origin",
        "null origin",
        "no origin",
        "wrong token, right origin",
    ],
)
async def test_a_state_changing_request_without_the_forgery_checks_is_refused(
    site: Site, headers: dict[str, str]
) -> None:
    await site.sign_in()
    if headers.pop("csrf", None):
        headers[sessions.CSRF_HEADER] = site.changing()[sessions.CSRF_HEADER]
    answer = await site.client.post("/api/v1/auth/logout", headers=headers)
    assert answer.status_code == 403
    (opened,) = await site.rows(tables.session)
    assert opened.revoked_at is None


async def test_a_token_of_another_session_is_refused(site: Site) -> None:
    await site.sign_in()
    other = sessions.csrf_token(sessions.new_token())
    answer = await site.client.post(
        "/api/v1/auth/logout", headers={"Origin": ORIGIN, sessions.CSRF_HEADER: other}
    )
    assert answer.status_code == 403


async def test_signing_out_ends_the_session_and_clears_the_cookies(site: Site) -> None:
    await site.sign_in()
    headers = site.changing()
    answer = await site.client.post("/api/v1/auth/logout", headers=headers)
    assert answer.status_code == 200
    cleared = set_cookies(answer)
    assert cleared[sessions.COOKIE][sessions.COOKIE]["max-age"] == "0"
    (opened,) = await site.rows(tables.session)
    assert opened.revoked_at == site.clock.now()
    # The old cookie no longer works, even if a browser kept it.
    site.client.cookies.set(sessions.COOKIE, "kept", domain="datalab.example")
    again = await site.client.post("/api/v1/auth/logout", headers=headers)
    assert again.status_code == 401
    events = [row for row in await site.rows(tables.audit_event) if row.event == "auth.sign_out"]
    assert [row.details["session_id"] for row in events] == [str(opened.id)]


async def test_no_cookie_or_an_unknown_cookie_is_not_signed_in(site: Site) -> None:
    assert (await site.client.post("/api/v1/auth/logout")).status_code == 401
    site.client.cookies.set(sessions.COOKIE, "x" * 200, domain="datalab.example")
    assert (await site.client.post("/api/v1/auth/logout")).status_code == 401


# --- Criterion 7: deactivated users ---------------------------------------------------------


@pytest.mark.req("FR-WS-021")
async def test_a_deactivated_user_cannot_sign_in_and_their_sessions_stop(site: Site) -> None:
    await site.sign_in()
    async with site.database.transaction() as connection:
        await connection.execute(update(tables.user).values(status="deactivated"))
    assert (
        await site.client.post("/api/v1/auth/logout", headers=site.changing())
    ).status_code == 401
    answer = await site.sign_in()
    assert answer.status_code == 401
    assert (await failures(site))[-1]["reason"] == "deactivated"
    assert len(await site.rows(tables.session)) == 1


async def test_an_email_of_another_user_is_refused(site: Site) -> None:
    await site.sign_in()
    answer = await site.sign_in(sub="subject-2")
    assert answer.status_code == 401
    assert (await failures(site))[-1]["reason"] == "email_conflict"


# --- Criterion 8: federated groups follow the claim ------------------------------------------


@pytest.mark.req("FR-WS-006")
async def test_groups_of_the_claim_are_the_users_federated_groups(site: Site) -> None:
    await site.sign_in(groups=["/Finance", "Sales", 42])
    (user,) = await site.rows(tables.user)
    local = uuid.uuid7()
    async with site.database.transaction() as connection:
        await connection.execute(
            insert(tables.group).values(id=local, name="Finance", origin="local")
        )
        await connection.execute(
            insert(tables.group_member).values(group_id=local, user_id=user.id)
        )

    async def memberships() -> set[tuple[str, str]]:
        names = {row.id: (row.name, row.origin) for row in await site.rows(tables.group)}
        return {names[row.group_id] for row in await site.rows(tables.group_member)}

    assert await memberships() == {
        ("Finance", "federated"),
        ("Sales", "federated"),
        ("Finance", "local"),
    }
    await site.sign_in(groups=["Sales"])
    # Removed from the claim, removed at the next sign-in; the local group is DataLab's own.
    assert await memberships() == {("Sales", "federated"), ("Finance", "local")}
    events = [row.event for row in await site.rows(tables.audit_event)]
    assert events.count("group.created") == 2
    assert events.count("group.member_removed") == 1


# --- The platform flag and two-factor -------------------------------------------------------


async def test_the_platform_flag_and_two_factor_come_from_the_token(site: Site) -> None:
    await site.sign_in(datalab_roles=["platform-admin"], amr=["pwd", "otp"])
    (user,) = await site.rows(tables.user)
    (opened,) = await site.rows(tables.session)
    assert user.is_platform_admin is True
    assert opened.two_factor is True
    await site.sign_in(datalab_roles=[], amr=["pwd"])
    (user,) = await site.rows(tables.user)
    assert user.is_platform_admin is False
    changed = [
        row
        for row in await site.rows(tables.audit_event)
        if row.event == "user.platform_admin_changed"
    ]
    assert [row.details["enabled"] for row in changed] == [False]


async def test_no_sign_in_without_a_public_host_name(
    migrated: ScratchDatabase, tmp_path: Path
) -> None:
    settings = config.load(ApiSettings, {"DL_STORAGE_PATH": str(tmp_path / "storage")})
    app = build(settings, migrated.runtime())
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url=ORIGIN) as client:
        assert (await client.get("/api/v1/auth/start")).status_code == 503


async def test_an_issuer_that_does_not_answer_refuses_the_sign_in(site: Site) -> None:
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    site.issuer.handle = down  # type: ignore[method-assign]  # the test's own issuer
    provider = site.client._transport.app.state.authentication.provider  # type: ignore[attr-defined]
    provider._http = httpx.AsyncClient(transport=httpx.MockTransport(down))
    provider._endpoints = None
    assert (await site.client.get("/api/v1/auth/start")).status_code == 503


async def test_the_browsers_address_is_the_one_the_gateway_forwards(site: Site) -> None:
    await site.sign_in()
    app = site.client._transport.app  # type: ignore[attr-defined]  # the site's application
    from datalab_api.auth.routes import User

    @app.get("/test/whoami")  # type: ignore[untyped-decorator]  # the application of the site
    async def whoami(user: User) -> dict[str, str | None]:
        return {"address": user.address}

    # A read needs no forgery token.
    forwarded = await site.client.get(
        "/test/whoami", headers={"X-Forwarded-For": "198.51.100.1, 192.0.2.9"}
    )
    assert forwarded.json() == {"address": "192.0.2.9"}
    unreadable = await site.client.get(
        "/test/whoami", headers={"X-Forwarded-For": "not-an-address"}
    )
    assert unreadable.json() == {"address": None}


# --- Part 2: profile, sessions, re-authentication --------------------------------------------


async def test_the_profile_shows_the_user_their_preferences_and_workspaces(site: Site) -> None:
    await site.sign_in(groups=["Sales"], datalab_roles=["platform-admin"])
    (user,) = await site.rows(tables.user)
    sales = next(row for row in await site.rows(tables.group) if row.name == "Sales")
    shared = uuid.uuid7()
    async with site.database.transaction() as connection:
        await connection.execute(insert(tables.workspace).values(id=shared, name="Analytics"))
        await connection.execute(
            insert(tables.workspace_member).values(
                workspace_id=shared, principal_id=sales.id, principal_type="group", role="viewer"
            )
        )
        await connection.execute(
            insert(tables.workspace_member).values(
                workspace_id=shared, principal_id=user.id, principal_type="user", role="editor"
            )
        )
    answer = await site.client.get("/api/v1/me")
    assert answer.status_code == 200
    body = answer.json()
    assert (body["id"], body["email"], body["display_name"], body["is_platform_admin"]) == (
        str(user.id),
        "ada@example.org",
        "Ada Lovelace",
        True,
    )
    assert body["preferences"] == {
        "language": None,
        "regional_format": None,
        "theme": None,
        "density": None,
    }
    # The personal workspace first; the highest of the user's and their groups' roles.
    assert [(item["name"], item["is_personal"], item["role"]) for item in body["workspaces"]] == [
        ("Ada Lovelace", True, "administrator"),
        ("Analytics", False, "editor"),
    ]


async def test_the_profile_needs_a_signed_in_user(site: Site) -> None:
    assert (await site.client.get("/api/v1/me")).status_code == 401
    assert (await site.client.get("/api/v1/me/sessions")).status_code == 401


@pytest.mark.req("FR-NAV-006")
async def test_a_user_changes_their_name_and_preferences(site: Site) -> None:
    await site.sign_in()
    change = {
        "display_name": "  Ada L.  ",
        "language": "fr",
        "regional_format": "fr-BE",
        "theme": "dark",
        "density": "comfortable",
    }
    answer = await site.client.patch("/api/v1/me", json=change, headers=site.changing())
    assert answer.status_code == 200, answer.text
    assert answer.json()["display_name"] == "Ada L."
    assert answer.json()["preferences"] == {
        "language": "fr",
        "regional_format": "fr-BE",
        "theme": "dark",
        "density": "comfortable",
    }
    # A preference given as null returns to its default; the others stay.
    again = await site.client.patch("/api/v1/me", json={"theme": None}, headers=site.changing())
    assert again.json()["preferences"]["theme"] is None
    assert again.json()["preferences"]["language"] == "fr"
    assert again.json()["display_name"] == "Ada L."


@pytest.mark.parametrize(
    "change",
    [
        {"email": "mallory@example.org"},
        {"is_platform_admin": True},
        {"display_name": "   "},
        {"display_name": "x" * 201},
        {"language": "de"},
        {"regional_format": "french"},
        {"theme": "blue"},
        {"density": 3},
    ],
)
async def test_a_profile_change_outside_the_allowed_fields_is_refused(
    site: Site, change: dict[str, object]
) -> None:
    await site.sign_in()
    answer = await site.client.patch("/api/v1/me", json=change, headers=site.changing())
    assert answer.status_code == 400, answer.text
    assert answer.json()["code"] == "malformed_request"
    (user,) = await site.rows(tables.user)
    assert (user.email, user.is_platform_admin, user.preferences) == ("ada@example.org", False, {})


async def test_a_profile_change_needs_the_forgery_checks(site: Site) -> None:
    await site.sign_in()
    answer = await site.client.patch("/api/v1/me", json={"theme": "dark"})
    assert answer.status_code == 403


# --- Criterion 6: revoking a session from /me/sessions -------------------------------------


@pytest.mark.req("FR-WS-005")
async def test_a_user_lists_their_sessions_and_revoking_one_ends_it_at_once(site: Site) -> None:
    laptop = site.browser()
    await laptop.sign_in()
    await site.sign_in()
    listed = (await site.client.get("/api/v1/me/sessions")).json()["items"]
    assert len(listed) == 2
    assert [item["current"] for item in listed].count(True) == 1
    other = next(item for item in listed if not item["current"])
    assert other["address"] == "203.0.113.7"
    assert (await laptop.client.get("/api/v1/me")).status_code == 200
    answer = await site.client.delete(f"/api/v1/me/sessions/{other['id']}", headers=site.changing())
    assert answer.status_code == 204
    # The laptop's next request is refused.
    assert (await laptop.client.get("/api/v1/me")).status_code == 401
    assert [
        item["id"] for item in (await site.client.get("/api/v1/me/sessions")).json()["items"]
    ] != [other["id"]]
    events = [
        row for row in await site.rows(tables.audit_event) if row.event == "auth.session_revoked"
    ]
    assert [(row.details["session_id"], row.details["reason"]) for row in events] == [
        (other["id"], "user")
    ]
    # Ended once: a second revocation finds nothing.
    again = await site.client.delete(f"/api/v1/me/sessions/{other['id']}", headers=site.changing())
    assert again.status_code == 404
    await laptop.client.aclose()


async def test_another_users_session_cannot_be_listed_or_revoked(site: Site) -> None:
    mallory = site.browser()
    await mallory.sign_in(sub="subject-m", email="mallory@example.org")
    await site.sign_in()
    mine = {item["id"] for item in (await site.client.get("/api/v1/me/sessions")).json()["items"]}
    theirs = (await mallory.client.get("/api/v1/me/sessions")).json()["items"]
    assert not mine & {item["id"] for item in theirs}
    answer = await site.client.delete(
        f"/api/v1/me/sessions/{theirs[0]['id']}", headers=site.changing()
    )
    assert answer.status_code == 404
    unknown = await site.client.delete(
        f"/api/v1/me/sessions/{uuid.uuid7()}", headers=site.changing()
    )
    assert unknown.status_code == 404
    assert (await mallory.client.get("/api/v1/me")).status_code == 200
    await mallory.client.aclose()


async def test_revoking_the_current_session_signs_out(site: Site) -> None:
    await site.sign_in()
    (current,) = (await site.client.get("/api/v1/me/sessions")).json()["items"]
    headers = site.changing()
    assert (
        await site.client.delete(f"/api/v1/me/sessions/{current['id']}", headers=headers)
    ).status_code == 204
    assert (await site.client.get("/api/v1/me")).status_code == 401


# --- Re-authentication -------------------------------------------------------------------------


async def reauthenticate(site: Site, return_to: str = "/settings", **claims: Any) -> httpx.Response:
    asked = await site.client.post(
        "/api/v1/auth/reauthenticate", json={"return_to": return_to}, headers=site.changing()
    )
    assert asked.status_code == 200, asked.text
    query = {
        name: values[0]
        for name, values in parse_qs(urlsplit(asked.json()["location"]).query).items()
    }
    assert (query["prompt"], query["max_age"]) == ("login", "0")
    site.issuer.claims = claims
    code = f"code-{uuid.uuid4()}"
    site.issuer.nonces[code] = query["nonce"]
    return await site.client.get(
        "/api/v1/auth/callback", params={"code": code, "state": query["state"]}
    )


async def test_re_authentication_renews_the_same_session(site: Site) -> None:
    await site.sign_in()
    before = site.client.cookies.get(sessions.COOKIE) or ""
    site.clock.advance(3600)
    answer = await reauthenticate(site, amr=["pwd", "otp"])
    assert answer.status_code == 302, answer.text
    assert answer.headers["location"] == "/settings"
    after = site.client.cookies.get(sessions.COOKIE) or ""
    assert after != before
    (opened,) = await site.rows(tables.session)
    assert opened.token_hash == sessions.digest(after)
    assert opened.authenticated_at == site.clock.now()
    assert opened.two_factor is True
    # The identifier before the renewal no longer works.
    stale = site.browser()
    stale.client.cookies.set(sessions.COOKIE, before, domain="datalab.example")
    assert (await stale.client.get("/api/v1/me")).status_code == 401
    assert (await site.client.get("/api/v1/me")).status_code == 200
    await stale.client.aclose()


async def test_re_authentication_as_someone_else_is_refused(site: Site) -> None:
    await site.sign_in()
    before = site.client.cookies.get(sessions.COOKIE) or ""
    answer = await reauthenticate(site, sub="subject-2", email="eve@example.org")
    assert answer.status_code == 401
    assert (await failures(site))[-1]["reason"] == "reauthentication"
    (opened,) = await site.rows(tables.session)
    assert opened.token_hash == sessions.digest(before)
    assert [row.subject for row in await site.rows(tables.user)] == ["subject-1"]


@pytest.mark.parametrize("auth_time", [None, "earlier"], ids=["missing", "before the request"])
async def test_re_authentication_without_a_new_authentication_is_refused(
    site: Site, auth_time: str | None
) -> None:
    # An issuer that ignores prompt=login gives back its old authentication time (OIDC Core
    # 3.1.2.1): the session stays as it was.
    await site.sign_in()
    before = site.client.cookies.get(sessions.COOKIE) or ""
    started = int(site.clock.now().timestamp())
    site.clock.advance(3600)
    answer = await reauthenticate(site, auth_time=None if auth_time is None else started - 120)
    assert answer.status_code == 401
    assert (await failures(site))[-1]["reason"] == "reauthentication"
    (opened,) = await site.rows(tables.session)
    assert opened.token_hash == sessions.digest(before)


async def test_re_authentication_needs_a_signed_in_user_and_the_forgery_checks(site: Site) -> None:
    assert (await site.client.post("/api/v1/auth/reauthenticate", json={})).status_code == 401
    await site.sign_in()
    assert (await site.client.post("/api/v1/auth/reauthenticate", json={})).status_code == 403
    answer = await site.client.post(
        "/api/v1/auth/reauthenticate",
        json={"return_to": "https://evil.example"},
        headers=site.changing(),
    )
    assert answer.status_code == 200
    assert (await site.rows(tables.sign_in_request))[-1].return_to == "/"


async def test_a_sensitive_action_needs_an_authentication_of_the_last_ten_minutes(
    site: Site,
) -> None:
    app = site.transport.app
    from datalab_api.auth.service import RecentUser

    @app.post("/test/sensitive")  # type: ignore[attr-defined,untyped-decorator]  # the site's application
    async def sensitive(user: RecentUser) -> dict[str, bool]:
        return {"done": True}

    await site.sign_in()
    site.clock.advance(9 * 60)
    assert (await site.client.post("/test/sensitive", headers=site.changing())).status_code == 200
    site.clock.advance(2 * 60)
    refused = await site.client.post("/test/sensitive", headers=site.changing())
    assert refused.status_code == 403
    assert refused.json()["code"] == "reauthentication_required"
    assert (await reauthenticate(site)).status_code == 302
    assert (await site.client.post("/test/sensitive", headers=site.changing())).status_code == 200


async def test_a_role_through_a_group_never_lowers_a_direct_one(site: Site) -> None:
    await site.sign_in(groups=["Sales"])
    (user,) = await site.rows(tables.user)
    sales = next(row for row in await site.rows(tables.group) if row.name == "Sales")
    for name, user_role, group_role in (
        ("A", "administrator", "viewer"),
        ("B", "viewer", "editor"),
    ):
        space = uuid.uuid7()
        async with site.database.transaction() as connection:
            await connection.execute(insert(tables.workspace).values(id=space, name=name))
            for principal, kind, role in (
                (user.id, "user", user_role),
                (sales.id, "group", group_role),
            ):
                await connection.execute(
                    insert(tables.workspace_member).values(
                        workspace_id=space, principal_id=principal, principal_type=kind, role=role
                    )
                )
    roles = {
        item["name"]: item["role"]
        for item in (await site.client.get("/api/v1/me")).json()["workspaces"]
    }
    assert (roles["A"], roles["B"]) == ("administrator", "editor")


async def test_re_authentication_with_an_issuer_that_does_not_answer_is_refused(site: Site) -> None:
    await site.sign_in()

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    provider = site.transport.app.state.authentication.provider  # type: ignore[attr-defined]
    provider._http = httpx.AsyncClient(transport=httpx.MockTransport(down))
    provider._endpoints = None
    answer = await site.client.post("/api/v1/auth/reauthenticate", json={}, headers=site.changing())
    assert answer.status_code == 503


# --- Signing out of the identity server (#89; authentication.md, "Sign-out (#89)") -----------


async def sealed_token(site: Site, session_id: uuid.UUID) -> str | None:
    """The identity token kept for a session, opened with the secrets envelope."""
    async with site.database.transaction() as connection:
        blob = (
            await connection.execute(
                select(tables.session.c.id_token).where(tables.session.c.id == session_id)
            )
        ).scalar_one()
        if blob is None:
            return None
        sealer = envelope.Envelope(site.masters, encryption.DatabaseKeys(connection))
        value = await sealer.decrypt(
            envelope.Scope(None), "session.id_token", session_id, bytes(blob)
        )
        return value.reveal()


def query_of(address: str) -> dict[str, str]:
    return {name: values[0] for name, values in parse_qs(urlsplit(address).query).items()}


async def sign_out(site: Site) -> httpx.Response:
    return await site.client.post("/api/v1/auth/logout", headers=site.changing())


@pytest.mark.req("FR-WS-005")
@pytest.mark.req("T-NET-09")
async def test_the_callback_keeps_the_identity_token_only_sealed(site: Site) -> None:
    await site.sign_in()
    (opened,) = await site.rows(tables.session)
    issued = site.issuer.issued[-1]
    assert opened.id_token is not None
    assert issued.encode() not in bytes(opened.id_token)
    assert issued.split(".")[1].encode() not in bytes(opened.id_token)
    assert await sealed_token(site, opened.id) == issued


@pytest.mark.req("FR-WS-005")
@pytest.mark.req("T-NET-09")
async def test_signing_out_sends_the_browser_to_end_the_identity_servers_session(
    site: Site, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    await site.sign_in()
    issued = site.issuer.issued[-1]
    answer = await sign_out(site)
    assert answer.status_code == 200, answer.text
    location = answer.json()["location"]
    assert location.startswith(END_SESSION + "?")
    assert query_of(location) == {
        "id_token_hint": issued,
        "client_id": CLIENT_ID,
        "post_logout_redirect_uri": f"{ORIGIN}/signed-out",
    }
    assert "__Host-dl_signed_out" not in set_cookies(answer)
    (opened,) = await site.rows(tables.session)
    assert opened.revoked_at == site.clock.now()
    assert opened.id_token is None
    # The token goes to the browser for the identity server, and nowhere else.
    details = [json.dumps(row.details) for row in await site.rows(tables.audit_event)]
    assert not any(issued in text or issued.split(".")[1] in text for text in details)
    assert issued.split(".")[1] not in caplog.text


@pytest.mark.req("FR-WS-005")
@pytest.mark.req("T-NET-09")
async def test_without_an_end_session_endpoint_the_next_sign_in_asks_for_a_password_once(
    site: Site,
) -> None:
    site.issuer.end_session = False
    await site.sign_in()
    answer = await sign_out(site)
    assert answer.status_code == 200, answer.text
    assert answer.json() == {"location": "/signed-out"}
    cookie = set_cookies(answer)["__Host-dl_signed_out"]["__Host-dl_signed_out"]
    assert (cookie["secure"], cookie["httponly"], cookie["samesite"], cookie["path"]) == (
        True,
        True,
        "lax",
        "/",
    )
    assert cookie["max-age"] == str(24 * 3600)
    (opened,) = await site.rows(tables.session)
    assert opened.id_token is None
    started = await site.client.get("/api/v1/auth/start")
    assert query_of(started.headers["location"])["prompt"] == "login"
    cleared = set_cookies(started)["__Host-dl_signed_out"]["__Host-dl_signed_out"]
    assert cleared["max-age"] == "0"
    site.client.cookies.delete("__Host-dl_signed_out")
    # Once: the next sign-in leaves the identity server free to use its session.
    _state, query = await site.start()
    assert "prompt" not in query


@pytest.mark.req("FR-WS-005")
async def test_a_browser_that_did_not_sign_out_is_not_asked_for_a_password(site: Site) -> None:
    site.issuer.end_session = False
    await site.sign_in()
    assert (await sign_out(site)).status_code == 200
    other = site.browser()
    _state, query = await other.start()
    assert "prompt" not in query
    await other.client.aclose()


@pytest.mark.req("FR-WS-005")
@pytest.mark.req("T-NET-09")
async def test_a_revoked_or_deactivated_session_no_longer_holds_its_identity_token(
    site: Site,
) -> None:
    await site.sign_in()
    (current,) = (await site.client.get("/api/v1/me/sessions")).json()["items"]
    assert (
        await site.client.delete(f"/api/v1/me/sessions/{current['id']}", headers=site.changing())
    ).status_code == 204
    # Signed in again, then deactivated by a platform administrator through the API.
    await site.sign_in()
    admin = site.browser()
    await admin.sign_in(
        sub="subject-admin", email="root@example.org", datalab_roles=["platform-admin"]
    )
    (ada,) = [row for row in await site.rows(tables.user) if row.email == "ada@example.org"]
    live = [row for row in await site.rows(tables.session) if row.revoked_at is None]
    assert [row.id_token is not None for row in live] == [True, True]
    deactivated = await admin.client.post(
        f"/api/v1/users/{ada.id}/deactivate", headers=admin.changing()
    )
    assert deactivated.status_code == 200, deactivated.text
    ended = [row for row in await site.rows(tables.session) if row.user_id == ada.id]
    assert len(ended) == 2
    assert all(row.revoked_at is not None and row.id_token is None for row in ended)
    # The constraint of the table: a revoked session never keeps a token.
    async with site.database.transaction() as connection:
        with pytest.raises(IntegrityError):
            await connection.execute(
                update(tables.session).values(revoked_at=site.clock.now(), id_token=b"x" * 64)
            )
    await admin.client.aclose()


@pytest.mark.req("FR-WS-005")
async def test_re_authentication_keeps_the_new_identity_token(site: Site) -> None:
    await site.sign_in()
    site.clock.advance(60)
    assert (await reauthenticate(site)).status_code == 302
    (opened,) = await site.rows(tables.session)
    assert await sealed_token(site, opened.id) == site.issuer.issued[-1]


@pytest.mark.req("FR-WS-005")
async def test_sign_out_refusals_are_unchanged(site: Site) -> None:
    assert (await site.client.post("/api/v1/auth/logout")).status_code == 401
    await site.sign_in()
    assert (
        await site.client.post("/api/v1/auth/logout", headers={"Origin": ORIGIN})
    ).status_code == 403
