# SPDX-License-Identifier: AGPL-3.0-or-later
"""Rate limits (WP-M1-08, acceptance criterion 5; authentication.md, "Rate limits"; #43).

Integration tests against the API with a controlled clock. Valkey is stood for by a counter in
memory, or by one that does not answer; PostgreSQL is a real scratch database.
"""

import asyncio
import dataclasses
import ssl
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any, Final

import httpx
import pytest
from datalab_api.app import build
from datalab_api.auth import limits, sessions
from datalab_api.auth import service as auth_setup
from datalab_api.auth.oidc import Provider
from datalab_api.auth.routes import Authentication
from datalab_api.db import migrate, tables
from datalab_api.settings import ApiSettings
from datalab_common import config
from datalab_common.clock import ManualClock
from datalab_common.config import SecretValue
from datalab_common.ratelimit import RateLimiter
from datalab_common.testing_postgres import ScratchDatabase
from datalab_common.testing_stack import STACK_SIGN_IN_LIMIT, Stack
from sqlalchemy import insert, select
from valkey.exceptions import ConnectionError as ValkeyConnectionError

pytestmark = pytest.mark.anyio

ORIGIN: Final = "https://datalab.example"
LIFETIMES: Final = sessions.Lifetimes(idle=timedelta(hours=8), maximum=timedelta(days=7))


class Memory:
    """Stands for Valkey: counters by name."""

    def __init__(self) -> None:
        self.counts: dict[str, int] = {}
        self.answering = True

    async def increment(self, name: str, *, ttl_seconds: int) -> int:
        if not self.answering:
            raise ValkeyConnectionError("no answer")
        self.counts[name] = self.counts.get(name, 0) + 1
        return self.counts[name]


@dataclass
class Site:
    database: ScratchDatabase
    clock: ManualClock
    transport: httpx.ASGITransport
    valkey: Memory

    def client(self, **headers: str) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=self.transport, base_url=ORIGIN, headers=headers)

    async def session(self) -> httpx.AsyncClient:
        """A browser signed in as a new user."""
        user_id = uuid.uuid7()
        async with self.database.transaction() as connection:
            await connection.execute(
                insert(tables.user).values(
                    id=user_id,
                    email=f"{user_id}@example.org",
                    display_name="Ada",
                    subject=str(user_id),
                    origin="federated",
                )
            )
            opened = await sessions.open_session(
                connection,
                user_id=user_id,
                method="federated",
                two_factor=False,
                idp_session_id=None,
                address=None,
                user_agent=None,
                now=self.clock.now(),
                lifetimes=LIFETIMES,
            )
        browser = self.client()
        browser.cookies.set(sessions.COOKIE, opened.token, domain="datalab.example")
        return browser

    async def token(self) -> httpx.AsyncClient:
        """A script with a read and write token of a new user."""
        browser = await self.session()
        token = browser.cookies[sessions.COOKIE]
        created = await browser.post(
            "/api/v1/me/tokens",
            json={
                "name": "script",
                "scopes": ["read", "write"],
                "expires_at": (self.clock.now() + timedelta(days=1)).isoformat(),
            },
            headers={"Origin": ORIGIN, sessions.CSRF_HEADER: sessions.csrf_token(token)},
        )
        assert created.status_code == 201, created.text
        return self.client(Authorization=f"Bearer {created.json()['value']}")


@pytest.fixture
async def site(
    database: ScratchDatabase, clock: ManualClock, tmp_path: Path
) -> AsyncIterator[Site]:
    await migrate.upgrade(database.engine)

    def unreachable(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no issuer in these tests")

    http = httpx.AsyncClient(transport=httpx.MockTransport(unreachable))
    valkey = Memory()
    authentication = Authentication(
        database=database.runtime(),
        provider=Provider(
            issuer="https://sso.example",
            discovery="https://sso.example/.well-known/openid-configuration",
            client_id="datalab",
            client_secret=SecretValue("s"),
            redirect_uri=f"{ORIGIN}/api/v1/auth/callback",
            groups_claim="groups",
            http=http,
            now=lambda: clock.now().timestamp(),
        ),
        clock=clock,
        lifetimes=LIFETIMES,
        origin=ORIGIN,
        method="federated",
        limiter=RateLimiter(valkey, clock),
    )
    settings = config.load(
        ApiSettings,
        {"DL_STORAGE_PATH": str(tmp_path / "storage"), "DL_HOSTNAME": "datalab.example"},
    )
    app = build(settings, database.runtime(), clock=clock, authentication=authentication)
    transport = httpx.ASGITransport(app=app, client=("203.0.113.7", 50000))
    yield Site(database, clock, transport, valkey)
    await http.aclose()


@pytest.fixture
def small(site: Site) -> None:
    """Limits of a few requests, so that a test reaches them quickly."""
    app: Any = site.transport.app
    app.state.authentication = dataclasses.replace(
        app.state.authentication,
        rates=limits.Rates.per_minute(sign_in=10, api_token=3, session=4),
    )


def test_the_default_limits_are_those_of_the_specification(tmp_path: Path) -> None:
    rates = limits.Rates.per_minute(sign_in=10, api_token=600, session=1200)
    assert limits.Rates() == rates
    settings = config.load(ApiSettings, {"DL_STORAGE_PATH": str(tmp_path)})
    assert (
        settings.rate_limit_sign_in,
        settings.rate_limit_token,
        settings.rate_limit_session,
    ) == (10, 600, 1200)


async def test_the_settings_change_the_limits(
    database: ScratchDatabase, clock: ManualClock, tmp_path: Path
) -> None:
    settings = config.load(
        ApiSettings,
        {
            "DL_STORAGE_PATH": str(tmp_path),
            "DL_HOSTNAME": "datalab.example",
            "DL_RATE_LIMIT_SIGN_IN": "20",
            "DL_RATE_LIMIT_TOKEN": "5",
            "DL_RATE_LIMIT_SESSION": "7",
        },
    )
    async with httpx.AsyncClient() as http:
        built = auth_setup.authentication(
            settings, database.runtime(), clock, SecretValue("s"), http
        )
    assert built.rates == limits.Rates.per_minute(sign_in=20, api_token=5, session=7)


@pytest.mark.parametrize("value", ["0", "-1", "ten", "1000001"])
def test_a_limit_out_of_bounds_is_refused(tmp_path: Path, value: str) -> None:
    with pytest.raises(config.ConfigurationError, match="DL_RATE_LIMIT_TOKEN"):
        config.load(ApiSettings, {"DL_STORAGE_PATH": str(tmp_path), "DL_RATE_LIMIT_TOKEN": value})


def headers(answer: httpx.Response) -> tuple[str | None, ...]:
    return tuple(
        answer.headers.get(name)
        for name in ("RateLimit-Limit", "RateLimit-Remaining", "RateLimit-Reset", "Retry-After")
    )


async def test_a_token_over_its_limit_is_refused_until_the_next_minute(
    site: Site, small: None
) -> None:
    script = await site.token()
    site.clock.advance(15)  # 15 seconds into the minute of the fixed clock
    seconds_left = 60 - int(site.clock.now().timestamp()) % 60
    answers = [await script.get("/api/v1/me") for _ in range(4)]
    assert [answer.status_code for answer in answers] == [200, 200, 200, 429]
    assert headers(answers[0]) == ("3", "2", str(seconds_left), None)
    assert headers(answers[2])[1] == "0"
    refused = answers[3]
    assert refused.json()["code"] == "rate_limited"
    assert headers(refused) == ("3", "0", str(seconds_left), str(seconds_left))
    site.clock.advance(seconds_left)
    assert (await script.get("/api/v1/me")).status_code == 200


async def test_one_token_over_its_limit_does_not_affect_another_user(
    site: Site, small: None
) -> None:
    first, second = await site.token(), await site.token()
    for _ in range(3):
        await first.get("/api/v1/me")
    assert (await first.get("/api/v1/me")).status_code == 429
    assert (await second.get("/api/v1/me")).status_code == 200
    # The limit is per token: its owner's session is counted apart.
    browser = await site.session()
    assert (await browser.get("/api/v1/me")).status_code == 200


async def test_a_session_over_its_limit_is_refused_and_others_are_not(
    site: Site, small: None
) -> None:
    ada, eve = await site.session(), await site.session()
    statuses = [(await ada.get("/api/v1/me")).status_code for _ in range(5)]
    assert statuses == [200, 200, 200, 200, 429]
    assert (await eve.get("/api/v1/me")).status_code == 200


async def test_a_refused_credential_is_not_counted(site: Site, small: None) -> None:
    for _ in range(10):
        stranger = site.client(Authorization="Bearer dlp_" + "A" * 43)
        assert (await stranger.get("/api/v1/me")).status_code == 401
    assert site.valkey.counts == {}


async def sign_ins(site: Site, address: str, count: int) -> list[int]:
    client = site.client(**{"X-Forwarded-For": address})
    # The issuer does not answer in these tests (503): the request is counted before that.
    return [(await client.get("/api/v1/auth/start")).status_code for _ in range(count)]


async def test_sign_in_is_limited_per_address(site: Site) -> None:
    assert await sign_ins(site, "198.51.100.1", 11) == [503] * 10 + [429]
    assert await sign_ins(site, "198.51.100.2", 1) == [503]
    refused = await site.client(**{"X-Forwarded-For": "198.51.100.1"}).get("/api/v1/auth/callback")
    assert refused.status_code == 429
    site.clock.advance(60)
    assert await sign_ins(site, "198.51.100.1", 1) == [503]


async def test_without_valkey_sign_in_is_counted_in_postgresql(site: Site) -> None:
    site.valkey.answering = False
    assert await sign_ins(site, "198.51.100.1", 11) == [503] * 10 + [429]
    assert await sign_ins(site, "198.51.100.2", 1) == [503]
    async with site.database.transaction() as connection:
        names = (await connection.execute(select(tables.rate_limit_counter.c.name))).scalars()
        assert {name.split(":")[1] for name in names} == {"198.51.100.1", "198.51.100.2"}
    # The next windows remove the counters of past ones.
    site.clock.advance(180)
    assert await sign_ins(site, "198.51.100.3", 1) == [503]
    async with site.database.transaction() as connection:
        rows: list[Any] = list(await connection.execute(select(tables.rate_limit_counter)))
    assert [row.name.split(":")[1] for row in rows] == ["198.51.100.3"]


async def test_without_valkey_sessions_and_tokens_are_relaxed(site: Site, small: None) -> None:
    script, browser = await site.token(), await site.session()
    site.valkey.answering = False
    for _ in range(6):
        assert (await script.get("/api/v1/me")).status_code == 200
        answer = await browser.get("/api/v1/me")
        assert answer.status_code == 200
        assert "RateLimit-Limit" not in answer.headers


async def test_the_headers_middleware_lets_other_scopes_through() -> None:
    seen: list[str] = []

    async def inner(scope: Any, receive: Any, send: Any) -> None:
        seen.append(scope["type"])

    async def nothing() -> dict[str, Any]:
        return {}

    async def ignore(message: Any) -> None:
        return None

    await limits.RateLimitHeaders(inner)({"type": "lifespan"}, nothing, ignore)
    assert seen == ["lifespan"]


async def test_a_slow_valkey_is_treated_as_not_answering(site: Site, small: None) -> None:
    async def slow(name: str, *, ttl_seconds: int) -> int:
        await asyncio.sleep(30)
        return 1

    browser = await site.session()
    site.valkey.increment = slow  # type: ignore[method-assign]
    started = time.monotonic()
    answer = await browser.get("/api/v1/me")
    assert answer.status_code == 200
    assert "RateLimit-Limit" not in answer.headers
    assert time.monotonic() - started < 5


# --- On the installed stack ----------------------------------------------------------------


def valkey_keys(stack: Stack, pattern: str) -> list[str]:
    command = (
        'REDISCLI_AUTH="$(cat /run/secrets/datalab/password)" valkey-cli --tls'
        " --cacert /run/secrets/datalab/tls/ca.pem --cert /run/secrets/datalab/tls/cert.pem"
        " --key /run/secrets/datalab/tls/key.pem --sni valkey -h 127.0.0.1"
        f" --scan --pattern '{pattern}'"
    )
    found = stack.compose("exec", "-T", "valkey", "sh", "-c", command).stdout
    return [line for line in found.splitlines() if line]


def test_on_the_stack_the_api_counts_in_valkey_over_tls(stack: Stack) -> None:
    """The API reaches Valkey with its certificate and password: a sign-in is counted there."""
    context = ssl.create_default_context(cafile=str(stack.authority))
    with httpx.Client(base_url="https://localhost", verify=context, timeout=10) as client:
        answer = client.get("/api/v1/auth/start")
    assert answer.status_code == 302, answer.text
    assert answer.headers["RateLimit-Limit"] == str(STACK_SIGN_IN_LIMIT)
    assert valkey_keys(stack, "datalab:rate_limit:sign_in:*")
