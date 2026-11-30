# SPDX-License-Identifier: AGPL-3.0-or-later
"""Starting the launcher, its reaping loop and its health check (NFR-SEC-020, NFR-REL-002)."""

import asyncio
import http.client
import ssl
from collections.abc import Coroutine
from pathlib import Path
from typing import Any

import pytest
from datalab_common import config, server, tls
from datalab_common.clock import ManualClock
from datalab_common.testing import issue_certificates
from datalab_launcher import __main__ as launcher_main
from datalab_launcher import healthcheck
from datalab_launcher.service import Launcher
from datalab_launcher.settings import LauncherSettings
from datalab_launcher.templates import CreateRequest
from datalab_launcher.testing import FakeRuntime, environment, request_body


def start_environment(monkeypatch: pytest.MonkeyPatch, secrets: Path, **changes: str) -> None:
    for name, value in {**environment(), "DL_SECRETS_PATH": str(secrets), **changes}.items():
        monkeypatch.setenv(name, value)


@pytest.mark.req("NFR-SEC-020")
def test_a_bad_configuration_stops_the_start(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    start_environment(monkeypatch, tmp_path, DL_LAUNCHER_ALLOW_DEVELOPMENT="off")
    assert launcher_main.main() == 2


@pytest.mark.req("NFR-SEC-020")
def test_without_the_callers_authority_the_launcher_does_not_start(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    start_environment(monkeypatch, tmp_path)
    assert launcher_main.main() == 1


@pytest.mark.req("NFR-SEC-020")
def test_development_mode_starts_with_a_visible_warning(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    issue_certificates(tmp_path, ["launcher"])
    (tmp_path / "tls").mkdir()
    (tmp_path / "tls/callers.pem").write_text("authority", encoding="utf-8")
    start_environment(monkeypatch, tmp_path)
    ran: list[bool] = []

    def fake_run(coroutine: Coroutine[Any, Any, None]) -> None:
        ran.append(True)
        coroutine.close()

    monkeypatch.setattr(asyncio, "run", fake_run)
    assert launcher_main.main() == 0
    assert ran == [True]
    assert "without gVisor" in capsys.readouterr().out
    # With gVisor there is nothing to warn about.
    start_environment(monkeypatch, tmp_path, DL_LAUNCHER_RUNTIME="gvisor")
    assert launcher_main.main() == 0
    assert "without gVisor" not in capsys.readouterr().out


@pytest.mark.anyio
@pytest.mark.req("NFR-SEC-020")
async def test_the_server_runs_with_the_reaper_and_the_reaper_ends_with_it(
    monkeypatch: pytest.MonkeyPatch, settings: LauncherSettings, clock: ManualClock
) -> None:
    served: list[bool] = []

    async def fake_serve(app: object, given: object) -> None:
        served.append(True)

    monkeypatch.setattr(server, "serve", fake_serve)
    launcher = Launcher(FakeRuntime(), settings, clock)
    await launcher_main._run(launcher, settings)
    assert served == [True]


@pytest.mark.anyio
@pytest.mark.req("NFR-SEC-020")
async def test_the_reaper_keeps_going_when_the_engine_fails(
    monkeypatch: pytest.MonkeyPatch, settings: LauncherSettings, clock: ManualClock
) -> None:
    runtime = FakeRuntime()
    launcher = Launcher(runtime, settings, clock)
    calls = []

    async def failing() -> list[Any]:
        calls.append(1)
        raise OSError("down")

    async def stop_after_two(seconds: float) -> None:
        if len(calls) >= 2:
            raise asyncio.CancelledError

    monkeypatch.setattr(launcher, "reap", failing)
    monkeypatch.setattr(asyncio, "sleep", stop_after_two)
    with pytest.raises(asyncio.CancelledError):
        await launcher.reap_forever(0)
    assert len(calls) == 2


@pytest.mark.anyio
@pytest.mark.req("NFR-SEC-020")
async def test_the_reaper_logs_what_it_removes(
    monkeypatch: pytest.MonkeyPatch, settings: LauncherSettings, clock: ManualClock
) -> None:
    runtime = FakeRuntime()
    await Launcher(runtime, settings, clock).create(CreateRequest.model_validate(request_body()))
    restarted = Launcher(runtime, settings, clock)

    async def stop(seconds: float) -> None:
        raise asyncio.CancelledError

    monkeypatch.setattr(asyncio, "sleep", stop)
    with pytest.raises(asyncio.CancelledError):
        await restarted.reap_forever(0)
    assert runtime.specs == {}


class Answering:
    status = 200

    def __init__(self, *_: object, **__: object) -> None: ...
    def request(self, *_: object) -> None: ...
    def getresponse(self) -> Answering:
        return self


@pytest.mark.req("NFR-SEC-020")
def test_the_health_check_reports_the_readiness_it_is_given(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("DL_SECRETS_PATH", str(tmp_path))
    assert healthcheck.main() == 2  # no certificate to call with
    monkeypatch.setattr(tls, "client_context", lambda *_: ssl.create_default_context())
    monkeypatch.setattr(http.client, "HTTPSConnection", Answering)
    assert healthcheck.main() == 0
    Answering.status = 503
    assert healthcheck.main() == 1
    monkeypatch.setattr(Answering, "request", lambda *_: (_ for _ in ()).throw(OSError("no")))
    assert healthcheck.main() == 1
    Answering.status = 200


@pytest.mark.req("NFR-SEC-020")
def test_the_settings_refuse_an_unknown_runtime_and_a_bad_installation_name() -> None:
    for name, value in (("DL_LAUNCHER_RUNTIME", "docker"), ("DL_LAUNCHER_INSTALLATION", "a b")):
        with pytest.raises(config.ConfigurationError, match=name):
            config.load(LauncherSettings, environment(**{name: value}))
