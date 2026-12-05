# SPDX-License-Identifier: AGPL-3.0-or-later
"""An API application on a migrated scratch database, with people signed in on demand."""

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any, Final

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from datalab_api.app import build
from datalab_api.auth import limits, sessions, signed, tokens
from datalab_api.auth import service as auth
from datalab_api.auth.oidc import Provider
from datalab_api.auth.routes import Authentication
from datalab_api.authz import service as authz
from datalab_api.db import migrate, tables
from datalab_api.documents import service as documents
from datalab_api.events import service as events
from datalab_api.settings import ApiSettings
from datalab_common import config, envelope
from datalab_common.clock import ManualClock
from datalab_common.config import SecretValue
from datalab_common.testing import write_master_key
from datalab_common.testing_postgres import ScratchDatabase
from sqlalchemy import insert

from .streams import MemoryValkey

ORIGIN: Final = "https://datalab.example"
LIFETIMES: Final = sessions.Lifetimes(idle=timedelta(hours=8), maximum=timedelta(days=7))


@dataclass
class FakeAccounts:
    """The bundled identity server's accounts, in memory."""

    held: dict[str, str] = field(default_factory=dict)
    removed: list[str] = field(default_factory=list)
    down: bool = False

    async def create(self, email: str, display_name: str, password: str) -> str:
        if self.down:
            raise auth.AccountsUnavailableError("down")
        if email.lower() in self.held.values():
            raise auth.AccountExistsError()
        subject = str(uuid.uuid4())
        self.held[subject] = email.lower()
        return subject

    async def remove(self, subject: str) -> None:
        self.held.pop(subject, None)
        self.removed.append(subject)


@dataclass
class ApiSite:
    database: ScratchDatabase
    clock: ManualClock
    transport: httpx.ASGITransport
    accounts: FakeAccounts
    valkey: MemoryValkey
    keys: signed.SigningKeys
    users: dict[str, uuid.UUID] = field(default_factory=dict)

    async def person(self, name: str, *, platform_admin: bool = False) -> uuid.UUID:
        """An active user with a personal workspace, as sign-in provisions one."""
        user_id = uuid.uuid7()
        async with self.database.transaction() as connection:
            await connection.execute(
                insert(tables.user).values(
                    id=user_id,
                    email=f"{name}@example.org",
                    display_name=name,
                    subject=name,
                    origin="federated",
                    is_platform_admin=platform_admin,
                )
            )
            await authz.create_personal_workspace(connection, user_id, f"{name} (personal)")
        self.users[name] = user_id
        return user_id

    async def session(self, name: str) -> httpx.AsyncClient:
        """A browser signed in as `name`."""
        async with self.database.transaction() as connection:
            opened = await sessions.open_session(
                connection,
                user_id=self.users[name],
                method="federated",
                two_factor=False,
                idp_session_id=None,
                address=None,
                user_agent=None,
                now=self.clock.now(),
                lifetimes=LIFETIMES,
            )
        client = httpx.AsyncClient(
            transport=self.transport,
            base_url=ORIGIN,
            headers={"Origin": ORIGIN, sessions.CSRF_HEADER: sessions.csrf_token(opened.token)},
        )
        client.cookies.set(sessions.COOKIE, opened.token, domain="datalab.example")
        return client

    async def token(
        self, name: str, scopes: list[str], workspace_id: uuid.UUID | None = None
    ) -> httpx.AsyncClient:
        """A script holding a personal token of `name`."""
        value = tokens.new_value()
        async with self.database.transaction() as connection:
            await connection.execute(
                insert(tables.api_token).values(
                    id=uuid.uuid7(),
                    user_id=self.users[name],
                    name="script",
                    token_hash=sessions.digest(value),
                    scopes=scopes,
                    workspace_id=workspace_id,
                    created_at=self.clock.now(),
                    expires_at=self.clock.now() + timedelta(days=1),
                )
            )
        return httpx.AsyncClient(
            transport=self.transport,
            base_url=ORIGIN,
            headers={"Authorization": f"Bearer {value}"},
        )


IMAGES: Final = "base=sha256:" + "0" * 64 + ",parser=sha256:" + "1" * 64


@pytest.fixture
def launcher_client() -> Any:
    """The launcher the application is given: none, unless a module provides one."""
    return None


@pytest.fixture
async def api_site(
    database: ScratchDatabase, clock: ManualClock, tmp_path: Path, launcher_client: Any
) -> AsyncIterator[ApiSite]:
    await migrate.upgrade(database.engine)

    def unreachable(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no issuer in this suite")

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
        rates=limits.Rates.per_minute(sign_in=10_000, api_token=10_000, session=10_000),
    )
    settings = config.load(
        ApiSettings,
        {
            "DL_STORAGE_PATH": str(tmp_path / "storage"),
            "DL_HOSTNAME": "datalab.example",
            "DL_LAUNCHER_IMAGES": IMAGES,
        },
    )
    write_master_key(tmp_path / "secrets")
    masters = envelope.MasterKeys.load(tmp_path / "secrets" / envelope.MASTER_FOLDER)
    keys = signed.SigningKeys(current=Ed25519PrivateKey.generate())
    # What the API service does at start: the keys that verify document tokens go to the table
    # the sync service reads.
    await documents.publish_keys(database.runtime(), keys)
    app = build(
        settings,
        database.runtime(),
        clock=clock,
        authentication=authentication,
        masters=masters,
        signing=keys,
        accounts=(accounts := FakeAccounts()),
        valkey=(valkey := MemoryValkey(clock)),
        # A stream of the endpoint ends quickly, so that a test reads its whole answer.
        event_timing=events.Timing(keep_alive=0.05, lifetime=0.2, retry=0.05, block_ms=20),
        launcher=launcher_client,
    )
    transport = httpx.ASGITransport(app=app, client=("203.0.113.7", 50000))
    yield ApiSite(database, clock, transport, accounts, valkey, keys)
    await http.aclose()


OPENAPI: Final = Path(__file__).resolve().parents[2] / "packages/api-client/openapi.json"


def assert_conforms(answer: httpx.Response, method: str, template: str) -> None:
    """The response validates against its operation in the generated OpenAPI file (contract
    test, WP-M1-12)."""
    import json

    from jsonschema import Draft202012Validator

    description = json.loads(OPENAPI.read_text(encoding="utf-8"))
    operation = description["paths"][template][method.lower()]
    documented = operation["responses"][str(answer.status_code)]
    schema = documented["content"]["application/json"]["schema"]
    validator = Draft202012Validator({**schema, "components": description["components"]})
    validator.validate(answer.json())
