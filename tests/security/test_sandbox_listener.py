# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sandbox tokens, the sandbox listener and the task kind end to end (WP-M1-43; NFR-SEC-020,
NFR-SEC-021, T-SBX-03; authentication.md, "Tokens"; sandbox.md, "Data access from a sandbox").

Core area. The launcher is the real one over its HTTP interface, on a runtime that holds
containers in memory; the API service is the real application. Each refusal is checked against
the same call made correctly, which succeeds: a call is refused for the reason under test.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any, Final

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from datalab_api.app import build
from datalab_api.auth import sessions, signed
from datalab_api.auth.oidc import Provider
from datalab_api.auth.routes import Authentication
from datalab_api.db import migrate, tables
from datalab_api.sandbox_api import service as sandbox_api
from datalab_api.settings import ApiSettings
from datalab_common import config
from datalab_common.clock import ManualClock
from datalab_common.config import SecretValue
from datalab_common.testing_postgres import ScratchDatabase
from datalab_launcher.app import build as build_launcher
from datalab_launcher.service import Launcher
from datalab_launcher.settings import LauncherSettings
from datalab_launcher.templates import CreateRequest
from datalab_launcher.testing import BASE, FakeRuntime, environment
from sqlalchemy import insert, select

pytestmark = pytest.mark.anyio

ORIGIN: Final = "https://datalab.example"
USER: Final = uuid.UUID("01900000-0000-7000-8000-0000000000a1")
WORKSPACE: Final = uuid.UUID("01900000-0000-7000-8000-0000000000a2")
OBJECT: Final = uuid.UUID("01900000-0000-7000-8000-0000000000a3")
CONTEXT: Final = "/sandbox/v1/context"
PONG: Final = '{"result": "pong", "context": {"sandbox_id": "%s"}}\n'


class Engine(FakeRuntime):
    """In-memory containers whose task ends when it starts, as `script` says."""

    script: str = "pong"

    def start(self, name: str) -> None:
        super().start(name)
        found = self.state[name]
        sandbox = name.removeprefix("datalab-sandbox-")
        if self.script == "pong":
            found.update(status="exited", exit_code=0, output=PONG % sandbox)
        elif self.script == "memory":
            found.update(status="exited", exit_code=137, oom=True)
        elif self.script == "failure":
            found.update(status="exited", exit_code=1, output="Traceback ...")
        # "hang": the task keeps running until its time limit.


@dataclass
class Site:
    client: httpx.AsyncClient
    listener: httpx.AsyncClient
    database: ScratchDatabase
    clock: ManualClock
    engine: Engine
    keys: signed.SigningKeys
    sandboxes: sandbox_api.Sandboxes
    core: Launcher
    app: Any
    slept: list[float]

    async def audit(self, event: str | None = None) -> list[Any]:
        async with self.database.transaction() as connection:
            rows = (
                await connection.execute(
                    select(tables.audit_event).order_by(tables.audit_event.c.seq)
                )
            ).all()
        return [row for row in rows if event is None or row.event == event]

    async def credentials(self) -> tuple[str, str]:
        """A real session of a user (its cookie value) and a real personal token of the same
        user, each good on the main API."""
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
                lifetimes=sessions.Lifetimes(idle=timedelta(hours=8), maximum=timedelta(days=7)),
            )
        created = await self.client.post(
            "/api/v1/me/tokens",
            json={
                "name": "script",
                "scopes": ["read"],
                "expires_at": (self.clock.now() + timedelta(days=30)).isoformat(),
            },
            headers={
                "Cookie": f"{sessions.COOKIE}={opened.token}",
                "Origin": ORIGIN,
                sessions.CSRF_HEADER: sessions.csrf_token(opened.token),
            },
        )
        assert created.status_code == 201, created.text
        return opened.token, str(created.json()["value"])

    async def token(self, sandbox_id: str = "a" * 32) -> str:
        """A sandbox token of a sandbox that lives: the launcher has started it for the subject."""
        if (await self.sandboxes.launcher.status(sandbox_id)) is None:  # type: ignore[union-attr]
            await self.core.create(
                CreateRequest(
                    kind="task",
                    image=BASE,
                    workspace_id=str(WORKSPACE),
                    user_id=str(USER),
                    object_id=str(OBJECT),
                    sandbox_id=sandbox_id,
                )
            )
        return self.sandboxes.issue(sandbox_api.Subject(USER, WORKSPACE, OBJECT, sandbox_id))

    def foreign(self, **changes: Any) -> str:
        """A token signed by this server's key, with the claims of `changes`."""
        wanted: dict[str, Any] = {
            "issuer": ORIGIN,
            "audience": "sandbox",
            "subject": str(USER),
            "lifetime": timedelta(minutes=15),
            "now": self.clock.now(),
            "bindings": {"workspace": str(WORKSPACE), "object": str(OBJECT), "sandbox": "a" * 32},
        }
        wanted.update(changes)
        return signed.issue(self.keys, **wanted)


@pytest.fixture
async def site(
    database: ScratchDatabase, clock: ManualClock, tmp_path: Path
) -> AsyncIterator[Site]:
    await migrate.upgrade(database.engine)
    engine = Engine()
    launcher_settings = config.load(LauncherSettings, environment())
    core = Launcher(engine, launcher_settings, clock)
    launcher_app = build_launcher(core, launcher_settings)
    launcher = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=launcher_app), base_url="https://launcher"
    )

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
        lifetimes=sessions.Lifetimes(idle=timedelta(hours=8), maximum=timedelta(days=7)),
        origin=ORIGIN,
        method="federated",
    )
    settings = config.load(
        ApiSettings,
        {
            "DL_STORAGE_PATH": str(tmp_path / "storage"),
            "DL_HOSTNAME": "datalab.example",
            "DL_LAUNCHER_IMAGES": f"base={BASE}",
        },
    )
    keys = signed.SigningKeys(Ed25519PrivateKey.generate())
    app = build(
        settings,
        database.runtime(),
        clock=clock,
        authentication=authentication,
        signing=keys,
        launcher=sandbox_api.LauncherClient(launcher),
    )
    sandboxes: sandbox_api.Sandboxes = app.state.sandboxes
    slept: list[float] = []

    async def sleep(seconds: float) -> None:
        # Time passes only here: the task's clock moves, and the launcher's with it.
        slept.append(seconds)
        clock.advance(seconds)

    sandboxes.sleep = sleep
    main = httpx.ASGITransport(app=app, client=("203.0.113.7", 50000))
    side = httpx.ASGITransport(app=app.state.sandbox_listener, client=("172.20.0.2", 50000))
    async with (
        httpx.AsyncClient(transport=main, base_url=ORIGIN) as client,
        httpx.AsyncClient(transport=side, base_url="http://sandbox-api:8090") as listener,
    ):
        yield Site(client, listener, database, clock, engine, keys, sandboxes, core, app, slept)
    await launcher.aclose()
    await http.aclose()


def bearer(value: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {value}"}


# --- Criterion 3: who the listener and the main API accept ----------------------------------


@pytest.mark.req("NFR-SEC-021")
@pytest.mark.req("T-SBX-03")
async def test_a_sandbox_token_is_bound_to_user_workspace_object_and_sandbox_for_15_minutes(
    site: Site,
) -> None:
    claims = jwt.decode(await site.token(), options={"verify_signature": False})
    assert claims["aud"] == "sandbox"
    assert claims["iss"] == ORIGIN
    assert claims["sub"] == str(USER)
    assert (claims["workspace"], claims["object"], claims["sandbox"]) == (
        str(WORKSPACE),
        str(OBJECT),
        "a" * 32,
    )
    assert claims["exp"] - claims["iat"] == 15 * 60
    assert claims["jti"]


@pytest.mark.req("NFR-SEC-021")
@pytest.mark.req("T-SBX-03")
async def test_the_listener_returns_the_subject_of_a_valid_sandbox_token(site: Site) -> None:
    answer = await site.listener.get(CONTEXT, headers=bearer(await site.token()))
    assert answer.status_code == 200, answer.text
    assert answer.json() == {
        "user_id": str(USER),
        "workspace_id": str(WORKSPACE),
        "object_id": str(OBJECT),
        "sandbox_id": "a" * 32,
    }


# Listener rows of the authorisation matrix (WP-M1-43, decision 9): the operation, each
# credential, and the status. The one that is accepted is the sandbox token of a live sandbox.
LISTENER_MATRIX: Final = {
    ("GET", CONTEXT): {
        "sandbox_token": 200,
        "expired_sandbox_token": 401,
        "stopped_sandbox_token": 401,
        "session_cookie": 401,
        "personal_token": 401,
        "other_audience": 401,
        "other_issuer": 401,
        "tampered": 401,
        "anonymous": 401,
    }
}


async def credential(site: Site, persona: str) -> dict[str, str]:
    if persona == "sandbox_token":
        return bearer(await site.token())
    if persona == "expired_sandbox_token":
        stale = await site.token()
        site.clock.advance(15 * 60)
        return bearer(stale)
    if persona == "stopped_sandbox_token":
        found = await site.token()
        await site.core.stop("a" * 32)
        return bearer(found)
    if persona in ("session_cookie", "personal_token"):
        cookie, personal = await site.credentials()
        wanted = (
            {"Cookie": f"{sessions.COOKIE}={cookie}"}
            if persona == "session_cookie"
            else bearer(personal)
        )
        # The control: the same header is a good credential on the main API.
        assert (await site.client.get("/api/v1/me", headers=wanted)).status_code == 200
        return wanted
    if persona == "other_audience":
        return bearer(site.foreign(audience="sync"))
    if persona == "other_issuer":
        return bearer(site.foreign(issuer="https://elsewhere.example"))
    if persona == "tampered":
        header, payload, signature = (await site.token()).split(".")
        return bearer(f"{header}.{payload}.{'A' if signature[0] != 'A' else 'B'}{signature[1:]}")
    return {}


@pytest.mark.req("NFR-SEC-021")
@pytest.mark.req("T-SBX-03")
@pytest.mark.parametrize(
    ("persona", "status"),
    [(name, code) for name, code in LISTENER_MATRIX[("GET", CONTEXT)].items()],
)
async def test_the_listener_refuses_every_credential_but_a_live_sandbox_token(
    site: Site, persona: str, status: int
) -> None:
    answer = await site.listener.get(CONTEXT, headers=await credential(site, persona))
    assert answer.status_code == status, answer.text
    if status == 401:
        # One answer for every refusal: the reason is for the audit log, not the caller.
        assert answer.json()["code"] == "not_authenticated"


@pytest.mark.req("NFR-SEC-021")
async def test_a_refused_token_is_audited_with_its_reason_and_never_with_its_value(
    site: Site,
) -> None:
    expired = await site.token()
    site.clock.advance(15 * 60)
    wrong = site.foreign(audience="sync")
    for value in (expired, wrong, "dlp_" + "A" * 43):
        assert (await site.listener.get(CONTEXT, headers=bearer(value))).status_code == 401
    # No credential at all is not a token to audit.
    assert (await site.listener.get(CONTEXT)).status_code == 401
    rows = await site.audit("auth.token_rejected")
    assert [row.details["reason"] for row in rows] == ["expired", "audience", "malformed"]
    assert {row.auth for row in rows} == {"sandbox_token"}
    for row in rows:
        assert row.outcome == "denied"
        assert not any(value in repr(tuple(row)) for value in (expired, wrong))


@pytest.mark.req("NFR-SEC-021")
@pytest.mark.req("T-SBX-03")
async def test_a_sandbox_token_is_refused_on_the_main_api(site: Site) -> None:
    token = await site.token()
    # The same call made with the token on its own listener is accepted.
    assert (await site.listener.get(CONTEXT, headers=bearer(token))).status_code == 200
    for path in (
        "/api/v1/me",
        "/api/v1/workspaces",
        "/api/v1/folders?workspace_id=" + str(WORKSPACE),
    ):
        refused = await site.client.get(path, headers=bearer(token))
        assert refused.status_code == 401, path
        assert refused.json()["code"] == "not_authenticated"


@pytest.mark.req("NFR-SEC-021")
async def test_the_listener_serves_no_session_and_no_api_route(site: Site) -> None:
    listener = site.app.state.sandbox_listener
    paths = {route.path for route in listener.routes if hasattr(route, "methods")}
    assert paths - {"/healthz", "/readyz"} == {CONTEXT}
    # And the main API has no sandbox route.
    assert (await site.client.get(CONTEXT, headers=bearer(await site.token()))).status_code == 404


@pytest.mark.req("NFR-SEC-021")
async def test_a_token_is_renewed_while_the_sandbox_lives_and_not_after(site: Site) -> None:
    first = await site.token()
    site.clock.advance(10 * 60)
    second = await site.sandboxes.renew("a" * 32)
    site.clock.advance(10 * 60)  # the first has now expired; the second has 5 minutes left
    assert (await site.listener.get(CONTEXT, headers=bearer(first))).status_code == 401
    assert (await site.listener.get(CONTEXT, headers=bearer(second))).status_code == 200
    await site.core.stop("a" * 32)
    with pytest.raises(sandbox_api.UnknownSandboxError):
        await site.sandboxes.renew("a" * 32)
    assert (await site.listener.get(CONTEXT, headers=bearer(second))).status_code == 401


# --- Criterion 8: the built-in task, and both audit events ----------------------------------


async def run(site: Site) -> sandbox_api.TaskResult:
    return await site.sandboxes.run_task(
        site.database.runtime(), user_id=USER, workspace_id=WORKSPACE, object_id=OBJECT
    )


@pytest.mark.req("NFR-SEC-020")
@pytest.mark.req("NFR-SEC-021")
async def test_the_built_in_task_returns_its_result_and_the_sandbox_is_stopped(site: Site) -> None:
    result = await run(site)
    assert result.result == "pong"
    assert result.sandbox_id == uuid.UUID(result.context["sandbox_id"])
    # Stopped afterwards: no container, no network, nothing live.
    assert site.engine.specs == {}
    assert site.engine.network_labels == {}
    started, stopped = await site.audit("sandbox.started"), await site.audit("sandbox.stopped")
    assert [row.details for row in started] == [
        {"kind": "task", "sandbox_id": str(result.sandbox_id)}
    ]
    assert [row.details for row in stopped] == [
        {"kind": "task", "sandbox_id": str(result.sandbox_id), "reason": "requested"}
    ]
    for row in (*started, *stopped):
        assert (row.workspace_id, row.object_id, row.on_behalf_of) == (WORKSPACE, OBJECT, USER)
    assert started[0].seq < stopped[0].seq


@pytest.mark.req("NFR-SEC-020")
async def test_the_token_the_sandbox_holds_is_the_one_the_listener_accepts(site: Site) -> None:
    reached, release = asyncio.Event(), asyncio.Event()

    async def gated(seconds: float) -> None:
        # The task is running: the test looks at it, then lets its time run out.
        reached.set()
        await release.wait()
        site.clock.advance(300)

    site.engine.script = "hang"
    site.sandboxes.sleep = gated
    task = asyncio.create_task(run(site))
    await reached.wait()
    (name,) = site.engine.specs
    (variable,) = [item for item in site.engine.specs[name]["Env"] if "TOKEN=" in item]
    held = variable.split("=", 1)[1]
    answer = await site.listener.get(CONTEXT, headers=bearer(held))
    assert answer.status_code == 200
    assert answer.json()["workspace_id"] == str(WORKSPACE)
    assert answer.json()["sandbox_id"] == name.removeprefix("datalab-sandbox-")
    assert site.engine.specs[name]["Env"][1] == "DL_SANDBOX_URL=http://sandbox-api:8090"
    release.set()
    with pytest.raises(sandbox_api.TaskLimitError):
        await task
    # The sandbox is stopped: its token is refused although it has not expired.
    assert (await site.listener.get(CONTEXT, headers=bearer(held))).status_code == 401


@pytest.mark.req("NFR-SEC-020")
async def test_a_started_event_is_not_written_for_a_sandbox_that_could_not_start(
    site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(name: str) -> None:
        raise OSError("no")

    monkeypatch.setattr(site.engine, "start", broken)
    with pytest.raises(sandbox_api.SandboxUnavailableError):
        await run(site)
    assert await site.audit("sandbox.started") == []
    assert site.engine.specs == {}


@pytest.mark.req("NFR-SEC-020")
async def test_a_started_sandbox_without_its_audit_event_is_stopped(
    site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    from datalab_api.audit.schemas import AuditError

    async def failing(*arguments: Any, **keywords: Any) -> int:
        raise AuditError("no")

    monkeypatch.setattr(sandbox_api.audit, "record", failing)
    with pytest.raises(AuditError):
        await run(site)
    # Action and event commit together or not at all: the sandbox the event does not record is
    # not left running, and nothing was written.
    assert site.engine.specs == {}
    assert site.engine.network_labels == {}
    assert await site.audit("sandbox.started") == []


# --- Criterion 4, caller side: a limit gives a clear error ----------------------------------


@pytest.mark.req("NFR-SEC-020")
@pytest.mark.req("NFR-REL-002")
async def test_a_task_that_exhausts_memory_gives_the_caller_a_clear_error(site: Site) -> None:
    neighbour = await site_neighbour(site)
    site.engine.script = "memory"
    with pytest.raises(sandbox_api.TaskLimitError) as error:
        await run(site)
    assert error.value.reason == "resource_limit"
    assert error.value.code == "sandbox_limit"
    (stopped,) = await site.audit("sandbox.stopped")
    assert stopped.details["reason"] == "resource_limit"
    # The API service answers the next call, and the other sandbox still runs.
    site.engine.script = "pong"
    assert (await run(site)).result == "pong"
    assert site.engine.state[f"datalab-sandbox-{neighbour}"]["status"] == "running"


async def site_neighbour(site: Site) -> str:
    """A sandbox of another workspace, created through the launcher, left running."""
    site.engine.script = "hang"
    assert site.sandboxes.launcher is not None
    created = await site.sandboxes.launcher.create(
        sandbox_id="b" * 32,
        workspace_id="ws-other",
        user_id="user-other",
        object_id="task-other",
        image=BASE,
        token=None,
        seconds=300,
    )
    site.engine.script = "pong"
    return created.sandbox_id


@pytest.mark.req("NFR-SEC-020")
@pytest.mark.req("NFR-REL-002")
async def test_a_task_past_its_time_limit_gives_the_caller_a_clear_error(site: Site) -> None:
    neighbour = await site_neighbour(site)
    site.engine.script = "hang"
    with pytest.raises(sandbox_api.TaskLimitError) as error:
        await run(site)
    assert error.value.reason == "time_limit"
    (stopped,) = await site.audit("sandbox.stopped")
    assert stopped.details["reason"] == "time_limit"
    assert site.slept  # it waited for the task, in small steps
    assert site.engine.state[f"datalab-sandbox-{neighbour}"]["status"] == "running"
    assert len(site.engine.specs) == 1


@pytest.mark.req("NFR-SEC-020")
async def test_a_task_that_runs_out_of_processes_or_disk_fails_with_its_exit_code(
    site: Site,
) -> None:
    # The sandbox's own limits stop such a task with an error of its own: the caller is told it
    # failed, with the exit code and nothing the task printed.
    site.engine.script = "failure"
    with pytest.raises(sandbox_api.TaskFailedError) as error:
        await run(site)
    assert error.value.code == "task_failed"
    assert error.value.exit_code == 1
    assert "Traceback" not in str(error.value)  # what the task printed is not passed on
    assert site.engine.specs == {}
    (stopped,) = await site.audit("sandbox.stopped")
    assert stopped.details["reason"] == "requested"


@pytest.mark.req("NFR-SEC-020")
async def test_a_sandbox_the_launcher_reaped_is_reported_with_its_reason(site: Site) -> None:
    site.engine.script = "hang"
    original = site.sandboxes.sleep

    async def reaping(seconds: float) -> None:
        # The launcher's own reaper removes the sandbox when its time is up, before the API
        # service notices; the launcher's answer says why it ended.
        await original(seconds)
        await site.core.reap()

    site.sandboxes.sleep = reaping
    with pytest.raises(sandbox_api.TaskLimitError) as error:
        await run(site)
    assert error.value.reason == "time_limit"
    (stopped,) = await site.audit("sandbox.stopped")
    assert stopped.details["reason"] == "time_limit"
    assert site.engine.specs == {}


@pytest.mark.req("NFR-SEC-020")
async def test_without_a_launcher_the_task_is_unavailable(site: Site) -> None:
    site.sandboxes.launcher = None
    with pytest.raises(sandbox_api.SandboxUnavailableError):
        await run(site)
    assert await site.audit("sandbox.started") == []


# --- The launcher's interface is for services, not users ------------------------------------

# Rows of the authorisation matrix for the launcher (WP-M1-43, decision 9): mutual TLS with the
# launcher-client certificate, no user permission, no token, no session.
LAUNCHER_ROWS: Final = {
    ("POST", "/v1/sandboxes"),
    ("GET", "/v1/sandboxes"),
    ("GET", "/v1/sandboxes/{sandbox_id}"),
    ("DELETE", "/v1/sandboxes/{sandbox_id}"),
}


@pytest.mark.req("NFR-SEC-020")
@pytest.mark.req("T-LCH-02")
async def test_every_launcher_operation_is_recorded_as_service_only(site: Site) -> None:
    app = build_launcher(
        Launcher(site.engine, config.load(LauncherSettings, environment()), site.clock),
        config.load(LauncherSettings, environment()),
    )
    found = {
        (method, route.path)  # type: ignore[attr-defined]
        for route in app.routes
        for method in getattr(route, "methods", ())
        if route.path.startswith("/v1/")  # type: ignore[attr-defined]
    }
    assert found == LAUNCHER_ROWS
    # No operation names a user permission, a scope or a session: none declares any.
    for route in app.routes:
        extra = getattr(route, "openapi_extra", None) or {}
        assert not any(key.startswith("x-datalab") for key in extra)


# --- What the token must agree with, and what happens when the launcher cannot answer -------


@pytest.mark.req("NFR-SEC-021")
@pytest.mark.req("T-SBX-03")
async def test_a_token_naming_a_user_other_than_the_one_the_sandbox_runs_for_is_refused(
    site: Site,
) -> None:
    await site.core.create(
        CreateRequest(
            kind="task",
            image=BASE,
            workspace_id=str(WORKSPACE),
            user_id="someone-else",
            object_id=str(OBJECT),
            sandbox_id="c" * 32,
        )
    )
    forged = site.sandboxes.issue(sandbox_api.Subject(USER, WORKSPACE, OBJECT, "c" * 32))
    assert (await site.listener.get(CONTEXT, headers=bearer(forged))).status_code == 401
    (row,) = await site.audit("auth.token_rejected")
    assert row.details == {"reason": "binding"}


@pytest.mark.req("NFR-SEC-021")
async def test_a_token_is_refused_while_the_launcher_cannot_say_the_sandbox_lives(
    site: Site,
) -> None:
    token = await site.token()
    assert (await site.listener.get(CONTEXT, headers=bearer(token))).status_code == 200
    launcher = site.sandboxes.launcher
    assert launcher is not None
    site.sandboxes.launcher = sandbox_api.LauncherClient(
        httpx.AsyncClient(
            transport=httpx.MockTransport(lambda request: httpx.Response(503)),
            base_url="https://launcher",
        )
    )
    assert (await site.listener.get(CONTEXT, headers=bearer(token))).status_code == 401
    site.sandboxes.launcher = None
    assert (await site.listener.get(CONTEXT, headers=bearer(token))).status_code == 401
    with pytest.raises(sandbox_api.UnknownSandboxError):
        await site.sandboxes.renew("a" * 32)
    assert {row.details["reason"] for row in await site.audit("auth.token_rejected")} == {
        "sandbox_ended"
    }


def client_with(handler: Any) -> sandbox_api.LauncherClient:
    return sandbox_api.LauncherClient(
        httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="https://launcher")
    )


@pytest.mark.req("NFR-SEC-020")
async def test_the_launcher_client_says_only_that_the_launcher_is_unavailable() -> None:
    def refused(request: httpx.Request) -> httpx.Response:
        return httpx.Response(422, json={"detail": "image /var/lib/secret"})

    def unreachable(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("launcher.internal:8000")

    def nonsense(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"unexpected": True})

    for handler in (refused, unreachable, nonsense):
        client = client_with(handler)
        with pytest.raises(sandbox_api.UnavailableError) as error:
            await client.status("a" * 32)
        assert "secret" not in str(error.value)
        assert "internal" not in str(error.value)
        with pytest.raises(sandbox_api.UnavailableError):
            await client.create(
                sandbox_id="a" * 32,
                workspace_id="w",
                user_id="u",
                object_id="o",
                image=BASE,
                token=None,
                seconds=5,
            )
    missing = client_with(lambda request: httpx.Response(404))
    assert await missing.status("a" * 32) is None
    assert await missing.stop("a" * 32) is None
    await missing.close()


@pytest.mark.req("NFR-SEC-020")
def test_the_api_settings_name_the_listener_the_launcher_and_the_images() -> None:
    found = config.load(ApiSettings, {})
    assert (found.sandbox_port, found.launcher_url, found.launcher_images) == (
        8090,
        "https://launcher:8000",
        (),
    )
    for name, value in (
        ("DL_SANDBOX_PORT", "8000"),  # the main API's own port
        ("DL_SANDBOX_PORT", "9100"),  # the metrics port
        ("DL_LAUNCHER_URL", "http://launcher:8000"),
        ("DL_LAUNCHER_IMAGES", "base=ubuntu:latest"),
        ("DL_LAUNCHER_IMAGES", f"base={BASE},base={BASE}"),
        ("DL_LAUNCHER_IMAGES", f"other={BASE}"),
    ):
        with pytest.raises(config.ConfigurationError, match=name):
            config.load(ApiSettings, {name: value})
    both = config.load(ApiSettings, {"DL_LAUNCHER_IMAGES": f"parser={BASE},base={BASE}"})
    assert both.launcher_images == (("base", BASE), ("parser", BASE))


@pytest.mark.req("NFR-SEC-021")
async def test_without_a_signing_key_no_token_is_issued_and_none_is_accepted(site: Site) -> None:
    token = await site.token()
    site.sandboxes.signing.keys = None
    assert (await site.listener.get(CONTEXT, headers=bearer(token))).status_code == 401
    with pytest.raises(sandbox_api.SandboxUnavailableError):
        site.sandboxes.issue(sandbox_api.Subject(USER, WORKSPACE, OBJECT, "a" * 32))


@pytest.mark.req("NFR-SEC-021")
@pytest.mark.parametrize(
    "bindings",
    [
        {},  # no binding at all
        {"workspace": str(WORKSPACE), "object": str(OBJECT)},  # no sandbox
        {"workspace": "not-a-uuid", "object": str(OBJECT), "sandbox": "a" * 32},
        {"workspace": str(WORKSPACE), "object": str(OBJECT), "sandbox": "A" * 32},
        {"workspace": str(WORKSPACE), "object": str(OBJECT), "sandbox": "../etc"},
    ],
)
async def test_a_token_without_its_bindings_is_refused_as_malformed(
    site: Site, bindings: dict[str, str]
) -> None:
    await site.token()
    assert (
        await site.listener.get(CONTEXT, headers=bearer(site.foreign(bindings=bindings)))
    ).status_code == 401
    (row,) = await site.audit("auth.token_rejected")
    assert row.details == {"reason": "malformed"}


@pytest.mark.req("NFR-SEC-020")
def test_a_task_that_ended_oddly_gives_the_caller_an_error_and_never_a_result() -> None:
    def ended(**changes: Any) -> sandbox_api.LauncherStatus:
        found: dict[str, Any] = {
            "sandbox_id": "a" * 32,
            "kind": "task",
            "state": "exited",
            "workspace_id": "w",
            "user_id": "u",
            "object_id": "o",
            "exit_code": 0,
            "output": '{"result": "pong"}',
        }
        return sandbox_api.LauncherStatus.model_validate({**found, **changes})

    identifier = uuid.uuid4()
    outcome = sandbox_api.Sandboxes._outcome
    assert outcome(identifier, ended(), "requested").result == "pong"
    for found, reason, error in (
        (None, "requested", sandbox_api.SandboxUnavailableError),  # lost
        (ended(), "orphaned", sandbox_api.SandboxUnavailableError),
        (ended(state="running"), "requested", sandbox_api.SandboxUnavailableError),
        (ended(oom_killed=True), "requested", sandbox_api.TaskLimitError),
        (ended(exit_code=2), "requested", sandbox_api.TaskFailedError),
        (ended(output="not json"), "requested", sandbox_api.TaskFailedError),
        (ended(output=""), "requested", sandbox_api.TaskFailedError),
        (ended(output='{"nothing": 1}'), "requested", sandbox_api.TaskFailedError),
    ):
        with pytest.raises(error):
            outcome(identifier, found, reason)


@pytest.mark.req("NFR-SEC-021")
def test_the_listener_server_has_no_access_log_and_trusts_no_forwarded_header() -> None:
    running = sandbox_api.listener_server(object(), 8090, "info")  # type: ignore[arg-type]
    assert running.config.port == 8090
    assert running.config.access_log is False
    assert running.config.proxy_headers is False
    assert running.config.ssl_certfile is None


@pytest.mark.req("NFR-SEC-021")
async def test_a_refusal_from_a_host_that_is_not_an_address_is_still_audited(site: Site) -> None:
    transport = httpx.ASGITransport(app=site.app.state.sandbox_listener, client=("not-an-ip", 1))
    async with httpx.AsyncClient(transport=transport, base_url="http://sandbox-api") as odd:
        assert (await odd.get(CONTEXT, headers=bearer("nonsense"))).status_code == 401
    (row,) = await site.audit("auth.token_rejected")
    assert row.source_addr is None


@pytest.mark.req("NFR-SEC-020")
@pytest.mark.req("T-SBX-02")
@pytest.mark.parametrize("peer", ["172.19.0.9", "10.0.0.5", "172.20.0.3"])
async def test_the_listener_refuses_a_valid_token_from_any_address_but_the_sandboxs_own(
    site: Site, peer: str
) -> None:
    token = await site.token()
    # The control: from the sandbox's own address (172.20.0.2) the token is good.
    assert (await site.listener.get(CONTEXT, headers=bearer(token))).status_code == 200
    # From the API's internal network, another sandbox's network or a neighbour on the same one,
    # the listener, which is bound to every interface, still refuses.
    transport = httpx.ASGITransport(app=site.app.state.sandbox_listener, client=(peer, 1))
    async with httpx.AsyncClient(transport=transport, base_url="http://sandbox-api") as other:
        assert (await other.get(CONTEXT, headers=bearer(token))).status_code == 401
    rows = await site.audit("auth.token_rejected")
    assert [row.details for row in rows] == [{"reason": "address"}]
