# SPDX-License-Identifier: AGPL-3.0-or-later
"""Personal API tokens (WP-M1-08; authentication.md, "Tokens"; #37).

Core area. Users and sessions are written straight into the database: the sign-in itself is
`test_sign_in.py`. Every refusal of a token gets the same answer, and the database never holds a
value from which a token could be recovered.
"""

import hashlib
import hmac
import re
import uuid
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Final

import httpx
import pytest
from datalab_api.app import build
from datalab_api.auth import sessions
from datalab_api.auth.oidc import Provider
from datalab_api.auth.routes import Authentication
from datalab_api.db import migrate, tables
from datalab_api.settings import ApiSettings
from datalab_common import config
from datalab_common.clock import ManualClock
from datalab_common.config import SecretValue
from datalab_common.testing_postgres import ScratchDatabase
from sqlalchemy import insert, select, update

pytestmark = [
    pytest.mark.anyio,
    pytest.mark.req("FR-WS-007"),
    pytest.mark.req("NFR-SEC-003"),
]

ORIGIN: Final = "https://datalab.example"
LIFETIMES: Final = sessions.Lifetimes(idle=timedelta(hours=8), maximum=timedelta(days=7))
FORMAT: Final = re.compile(r"dlp_[A-Za-z0-9_-]{43}")


@dataclass
class Site:
    client: httpx.AsyncClient
    database: ScratchDatabase
    clock: ManualClock
    transport: httpx.ASGITransport

    async def rows(self, table: Any) -> list[Any]:
        async with self.database.transaction() as connection:
            return list((await connection.execute(select(table))).all())

    async def events(self, name: str) -> list[dict[str, Any]]:
        return [row.details for row in await self.rows(tables.audit_event) if row.event == name]

    async def user(self, *, admin: bool = False, email: str | None = None) -> uuid.UUID:
        user_id = uuid.uuid7()
        async with self.database.transaction() as connection:
            await connection.execute(
                insert(tables.user).values(
                    id=user_id,
                    email=email or f"{user_id}@example.org",
                    display_name="Ada",
                    subject=str(user_id),
                    origin="federated",
                    is_platform_admin=admin,
                )
            )
        return user_id

    async def browser(self, user_id: uuid.UUID, *, minutes_ago: int = 0) -> Browser:
        """A browser with a session of this user, authenticated `minutes_ago`."""
        now = self.clock.now()
        async with self.database.transaction() as connection:
            opened = await sessions.open_session(
                connection,
                user_id=user_id,
                method="federated",
                two_factor=False,
                idp_session_id=None,
                address=None,
                user_agent=None,
                now=now,
                lifetimes=LIFETIMES,
            )
            await connection.execute(
                update(tables.session)
                .where(tables.session.c.id == opened.session_id)
                .values(authenticated_at=now - timedelta(minutes=minutes_ago))
            )
        client = httpx.AsyncClient(transport=self.transport, base_url=ORIGIN)
        client.cookies.set(sessions.COOKIE, opened.token, domain="datalab.example")
        return Browser(client, opened.token, self)

    def script(self, value: str) -> httpx.AsyncClient:
        """A script calling the API with a token and no cookie."""
        return httpx.AsyncClient(
            transport=self.transport,
            base_url=ORIGIN,
            headers={"Authorization": f"Bearer {value}"},
        )


@dataclass
class Browser:
    client: httpx.AsyncClient
    token: str
    site: Site

    def changing(self) -> dict[str, str]:
        return {"Origin": ORIGIN, sessions.CSRF_HEADER: sessions.csrf_token(self.token)}

    async def create(self, **body: Any) -> httpx.Response:
        wanted: dict[str, Any] = {
            "name": "script",
            "scopes": ["read"],
            "expires_at": (self.site.clock.now() + timedelta(days=30)).isoformat(),
        }
        wanted.update(body)
        wanted = {name: value for name, value in wanted.items() if value is not None}
        return await self.client.post("/api/v1/me/tokens", json=wanted, headers=self.changing())

    async def value(self, **body: Any) -> str:
        answer = await self.create(**body)
        assert answer.status_code == 201, answer.text
        return str(answer.json()["value"])


@pytest.fixture
async def site(
    database: ScratchDatabase, clock: ManualClock, tmp_path: Path
) -> AsyncIterator[Site]:
    await migrate.upgrade(database.engine)

    def unreachable(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no issuer in these tests")

    http = httpx.AsyncClient(transport=httpx.MockTransport(unreachable))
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
    )
    settings = config.load(
        ApiSettings,
        {"DL_STORAGE_PATH": str(tmp_path / "storage"), "DL_HOSTNAME": "datalab.example"},
    )
    app = build(settings, database.runtime(), clock=clock, authentication=authentication)
    transport = httpx.ASGITransport(app=app, client=("203.0.113.7", 50000))
    async with httpx.AsyncClient(transport=transport, base_url=ORIGIN) as client:
        yield Site(client, database, clock, transport)
    await http.aclose()


@pytest.fixture
async def ada(site: Site) -> Browser:
    return await site.browser(await site.user())


def refusal(answer: httpx.Response) -> tuple[int, str, str]:
    """What a refused caller sees, without the per-request reference."""
    body = answer.json()
    return answer.status_code, body["code"], body["title"]


# --- Criterion 1: shown once, stored as a hash ----------------------------------------------


@pytest.mark.req("FR-WS-007")
@pytest.mark.req("NFR-SEC-003")
async def test_the_value_is_returned_once_and_only_its_hash_is_kept(ada: Browser) -> None:
    answer = await ada.create(name="nightly export", scopes=["write", "read"])
    assert answer.status_code == 201, answer.text
    created = answer.json()
    value = created["value"]
    assert FORMAT.fullmatch(value)
    assert created["scopes"] == ["read", "write"]
    (row,) = await ada.site.rows(tables.api_token)
    assert row.token_hash == hashlib.sha256(value.encode()).digest()
    assert value not in repr(tuple(row)) and value[4:] not in repr(tuple(row))
    # The list never shows the value, nor the hash.
    listed = (await ada.client.get("/api/v1/me/tokens")).json()["items"]
    assert [item["id"] for item in listed] == [created["id"]]
    assert "value" not in listed[0] and "token_hash" not in listed[0]
    assert value not in (await ada.client.get("/api/v1/me/tokens")).text
    (event,) = await ada.site.events("auth.token_created")
    assert event == {"token_id": created["id"], "scopes": ["read", "write"], "expires_in_days": 30}
    assert value not in repr(await ada.site.rows(tables.audit_event))


async def test_two_tokens_never_share_a_value(ada: Browser) -> None:
    assert await ada.value() != await ada.value()


# --- Criterion 2: the owner, or one refusal for everything else ----------------------------


@pytest.mark.req("FR-WS-007")
async def test_a_token_authenticates_as_its_owner_without_forgery_checks(ada: Browser) -> None:
    value = await ada.value(scopes=["read", "write"])
    async with ada.site.script(value) as script:
        mine = await script.get("/api/v1/me")
        assert mine.status_code == 200, mine.text
        assert mine.json()["display_name"] == "Ada"
        # No X-DL-CSRF, no Origin: a token is not a cookie a browser sends on its own.
        changed = await script.patch("/api/v1/me", json={"theme": "dark"})
        assert changed.status_code == 200, changed.text
        assert changed.json()["preferences"]["theme"] == "dark"


async def test_the_last_use_is_recorded_at_most_once_a_minute(ada: Browser) -> None:
    value = await ada.value()
    site = ada.site
    async with site.script(value) as script:
        await script.get("/api/v1/me")
        first = site.clock.now()
        site.clock.advance(30)
        await script.get("/api/v1/me")
        assert [row.last_used_at for row in await site.rows(tables.api_token)] == [first]
        site.clock.advance(31)
        await script.get("/api/v1/me")
        assert [row.last_used_at for row in await site.rows(tables.api_token)] == [site.clock.now()]


async def refused_alike(site: Site, values: list[str]) -> set[tuple[int, str, str]]:
    found = set()
    for value in values:
        async with site.script(value) as script:
            found.add(refusal(await script.get("/api/v1/me")))
    return found


@pytest.mark.req("FR-WS-007")
async def test_revoked_expired_malformed_or_unknown_tokens_get_the_same_refusal(
    ada: Browser,
) -> None:
    site = ada.site
    revoked = await ada.value()
    (row,) = await site.rows(tables.api_token)
    revoking = await ada.client.delete(f"/api/v1/me/tokens/{row.id}", headers=ada.changing())
    assert revoking.status_code == 204
    expired = await ada.value(expires_at=(site.clock.now() + timedelta(days=1)).isoformat())
    site.clock.advance(2 * 86400)
    unknown = "dlp_" + "A" * 43
    malformed = [
        "dlp_short",
        "dlx_" + "A" * 43,
        "dlp_" + "A" * 42 + "=",
        "dlp_" + "A" * 44,
        "dlp_" + "A" * 4000,
    ]
    (seen,) = await refused_alike(site, [revoked, expired, unknown, *malformed])
    assert seen[:2] == (401, "not_authenticated")
    # Only a token that exists has an id to audit; unknown and malformed ones are not recorded.
    rejected = await site.events("auth.token_rejected")
    assert sorted(event["reason"] for event in rejected) == ["expired", "revoked"]
    assert all(set(event) == {"token_id", "reason"} for event in rejected)


@pytest.mark.parametrize(
    "header",
    ["Bearer", "Bearer ", "Basic dXNlcjpwYXNz", "bearer", "Token dlp_x"],
)
async def test_an_authorization_header_that_is_not_a_bearer_token_is_refused(
    site: Site, header: str
) -> None:
    answer = await site.client.get("/api/v1/me", headers={"Authorization": header})
    assert answer.status_code == 401


async def test_a_token_with_a_session_cookie_is_refused(ada: Browser) -> None:
    value = await ada.value()
    answer = await ada.client.get("/api/v1/me", headers={"Authorization": f"Bearer {value}"})
    assert answer.status_code == 401


async def test_a_token_bound_to_an_address_range_works_only_from_it(ada: Browser) -> None:
    outside = await ada.value(allowed_range="198.51.100.0/24")
    inside = await ada.value(allowed_range="203.0.113.0/24")
    async with ada.site.script(outside) as script:
        assert (await script.get("/api/v1/me")).status_code == 401
    async with ada.site.script(inside) as script:
        assert (await script.get("/api/v1/me")).status_code == 200
    assert [event["reason"] for event in await ada.site.events("auth.token_rejected")] == [
        "address"
    ]


async def test_a_token_bound_to_an_address_range_is_refused_when_the_address_is_unknown(
    ada: Browser,
) -> None:
    value = await ada.value(allowed_range="203.0.113.0/24")
    async with ada.site.script(value) as script:
        answer = await script.get("/api/v1/me", headers={"X-Forwarded-For": "unknown"})
    assert answer.status_code == 401
    assert [event["reason"] for event in await ada.site.events("auth.token_rejected")] == [
        "address"
    ]


# --- Criterion 3: the scope limits what a token may call -----------------------------------


@pytest.mark.req("FR-WS-007")
async def test_a_read_token_is_refused_on_a_state_changing_operation(ada: Browser) -> None:
    value = await ada.value(scopes=["read"])
    async with ada.site.script(value) as script:
        assert (await script.get("/api/v1/me")).status_code == 200
        answer = await script.patch("/api/v1/me", json={"theme": "dark"})
        assert answer.status_code == 403
        assert answer.json()["code"] == "permission_denied"
    (user,) = await ada.site.rows(tables.user)
    assert user.preferences == {}


async def test_a_token_without_read_cannot_read(ada: Browser) -> None:
    value = await ada.value(scopes=["run"])
    async with ada.site.script(value) as script:
        assert (await script.get("/api/v1/me")).status_code == 403


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/v1/me/tokens"),
        ("POST", "/api/v1/me/tokens"),
        ("DELETE", f"/api/v1/me/tokens/{uuid.UUID(int=1)}"),
        ("GET", "/api/v1/me/sessions"),
        ("DELETE", f"/api/v1/me/sessions/{uuid.UUID(int=1)}"),
        ("POST", "/api/v1/auth/logout"),
        ("POST", "/api/v1/auth/reauthenticate"),
    ],
)
async def test_tokens_and_sessions_are_managed_only_from_a_session(
    ada: Browser, method: str, path: str
) -> None:
    value = await ada.value(scopes=["read", "write", "run"])
    async with ada.site.script(value) as script:
        answer = await script.request(method, path, json={})
    assert answer.status_code == 403
    assert len(await ada.site.rows(tables.api_token)) == 1


# --- Criterion 4: deactivating the owner ends every token at once --------------------------


@pytest.mark.req("FR-WS-021")
@pytest.mark.req("FR-WS-007")
async def test_deactivating_the_owner_makes_every_token_fail_at_once(ada: Browser) -> None:
    first, second = await ada.value(), await ada.value(scopes=["read", "write"])
    async with ada.site.script(first) as script:
        assert (await script.get("/api/v1/me")).status_code == 200
    async with ada.site.database.transaction() as connection:
        await connection.execute(update(tables.user).values(status="deactivated"))
    for value in (first, second):
        async with ada.site.script(value) as script:
            assert (await script.get("/api/v1/me")).status_code == 401
    reasons = [event["reason"] for event in await ada.site.events("auth.token_rejected")]
    assert reasons == ["deactivated", "deactivated"]


# --- Criterion 6: constant-time comparison --------------------------------------------------


@pytest.mark.req("NFR-SEC-003")
async def test_the_token_is_compared_to_the_stored_hash_in_constant_time(
    ada: Browser, monkeypatch: pytest.MonkeyPatch
) -> None:
    value = await ada.value()
    compared: list[tuple[bytes, bytes]] = []
    original: Callable[[bytes, bytes], bool] = hmac.compare_digest

    def spy(left: bytes, right: bytes) -> bool:
        compared.append((left, right))
        return original(left, right)

    monkeypatch.setattr(hmac, "compare_digest", spy)
    async with ada.site.script(value) as script:
        assert (await script.get("/api/v1/me")).status_code == 200
    digest = hashlib.sha256(value.encode()).digest()
    assert compared == [(digest, digest)]


# --- Criterion 7: recent authentication to create ------------------------------------------


@pytest.mark.req("FR-WS-007")
async def test_creating_a_token_needs_a_recent_authentication(site: Site) -> None:
    stale = await site.browser(await site.user(), minutes_ago=11)
    answer = await stale.create()
    assert answer.status_code == 403
    assert answer.json()["code"] == "reauthentication_required"
    assert await site.rows(tables.api_token) == []
    assert await site.events("auth.token_created") == []
    # Listing and revoking do not need it.
    assert (await stale.client.get("/api/v1/me/tokens")).status_code == 200


async def test_creating_a_token_needs_the_forgery_checks(ada: Browser) -> None:
    answer = await ada.client.post(
        "/api/v1/me/tokens",
        json={
            "name": "x",
            "scopes": ["read"],
            "expires_at": (ada.site.clock.now() + timedelta(days=1)).isoformat(),
        },
    )
    assert answer.status_code == 403
    assert await ada.site.rows(tables.api_token) == []


# --- Creation input --------------------------------------------------------------------------


def later(site: Site, **delta: float) -> str:
    return (site.clock.now() + timedelta(**delta)).isoformat()


@pytest.mark.parametrize(
    "change",
    [
        lambda site: {"expires_at": None},
        lambda site: {"expires_at": later(site, seconds=-1)},
        lambda site: {"expires_at": later(site, days=366)},
        lambda site: {"expires_at": "tomorrow"},
        lambda site: {"scopes": []},
        lambda site: {"scopes": ["read", "delete"]},
        lambda site: {"name": ""},
        lambda site: {"name": "x" * 101},
        lambda site: {"allowed_range": "not a range"},
        lambda site: {"allowed_range": "203.0.113.7/24"},
        lambda site: {"user_id": str(uuid.uuid4())},
        lambda site: {"expires_at": "2027-01-01T00:00:00"},
    ],
    ids=[
        "no expiry",
        "expired",
        "over a year",
        "not a date",
        "no scope",
        "unknown scope",
        "empty name",
        "long name",
        "bad range",
        "host bits in range",
        "server field",
        "no time zone",
    ],
)
@pytest.mark.req("FR-WS-007")
async def test_a_token_request_outside_the_rules_is_refused(
    ada: Browser, change: Callable[[Site], dict[str, Any]]
) -> None:
    answer = await ada.create(**change(ada.site))
    assert answer.status_code == 400, answer.text
    assert answer.json()["code"] == "malformed_request"
    assert await ada.site.rows(tables.api_token) == []


async def test_a_year_is_the_longest_lifetime(ada: Browser) -> None:
    answer = await ada.create(expires_at=later(ada.site, days=365))
    assert answer.status_code == 201, answer.text
    (event,) = await ada.site.events("auth.token_created")
    assert event["expires_in_days"] == 365


async def test_the_admin_scope_is_only_for_platform_administrators(site: Site) -> None:
    ada = await site.browser(await site.user())
    refused = await ada.create(scopes=["admin"])
    assert refused.status_code == 403
    assert refused.json()["code"] == "permission_denied"
    root = await site.browser(await site.user(admin=True))
    assert (await root.create(scopes=["admin"])).status_code == 201


async def test_a_token_bound_to_a_workspace_needs_a_membership(site: Site) -> None:
    user_id = await site.user()
    ada = await site.browser(user_id)
    mine, other = uuid.uuid7(), uuid.uuid7()
    async with site.database.transaction() as connection:
        await connection.execute(
            insert(tables.workspace),
            [{"id": mine, "name": "Mine"}, {"id": other, "name": "Other"}],
        )
        await connection.execute(
            insert(tables.workspace_member).values(
                workspace_id=mine, principal_id=user_id, principal_type="user", role="viewer"
            )
        )
    assert (await ada.create(workspace_id=str(other))).status_code == 404
    created = await ada.create(workspace_id=str(mine))
    assert created.status_code == 201
    assert created.json()["workspace_id"] == str(mine)


# --- Listing and revocation ------------------------------------------------------------------


@pytest.mark.req("FR-WS-007")
async def test_a_user_lists_and_revokes_only_their_own_tokens(site: Site) -> None:
    ada = await site.browser(await site.user())
    eve = await site.browser(await site.user())
    hers = (await eve.create()).json()["id"]
    value = await ada.value(name="mine")
    listed = (await ada.client.get("/api/v1/me/tokens")).json()["items"]
    assert [item["name"] for item in listed] == ["mine"]
    mine = listed[0]["id"]
    # Another user's token is not found, and stays.
    other = await ada.client.delete(f"/api/v1/me/tokens/{hers}", headers=ada.changing())
    assert other.status_code == 404
    gone = await ada.client.delete(f"/api/v1/me/tokens/{mine}", headers=ada.changing())
    assert gone.status_code == 204
    again = await ada.client.delete(f"/api/v1/me/tokens/{mine}", headers=ada.changing())
    assert again.status_code == 404
    async with site.script(value) as script:
        assert (await script.get("/api/v1/me")).status_code == 401
    assert (await ada.client.get("/api/v1/me/tokens")).json()["items"] == []
    assert await site.events("auth.token_revoked") == [{"token_id": mine}]
    assert len((await eve.client.get("/api/v1/me/tokens")).json()["items"]) == 1


async def test_an_expired_token_is_still_listed(site: Site) -> None:
    user_id = await site.user()
    await (await site.browser(user_id)).value(expires_at=later(site, days=1))
    site.clock.advance(2 * 86400)
    # The first session has gone idle meanwhile: the user signs in again.
    again = await site.browser(user_id)
    (item,) = (await again.client.get("/api/v1/me/tokens")).json()["items"]
    assert datetime.fromisoformat(item["expires_at"]) < site.clock.now()


async def test_revoking_needs_the_forgery_checks(ada: Browser) -> None:
    await ada.value()
    (row,) = await ada.site.rows(tables.api_token)
    assert (await ada.client.delete(f"/api/v1/me/tokens/{row.id}")).status_code == 403
    (row,) = await ada.site.rows(tables.api_token)
    assert row.revoked_at is None


async def test_without_a_session_tokens_cannot_be_listed(site: Site) -> None:
    assert (await site.client.get("/api/v1/me/tokens")).status_code == 401
