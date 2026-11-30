# SPDX-License-Identifier: AGPL-3.0-or-later
"""One network per sandbox, labels of the installation, and what a caller learns of a finished
task (NFR-SEC-020, T-SBX-02, T-SBX-12; #185, decisions 6 and 7; #187, items 1, 5, 18 and 19)."""

import asyncio
import dataclasses
from typing import Any

import pytest
from datalab_common.clock import ManualClock
from datalab_common.errors import ConflictError
from datalab_launcher.service import Launcher
from datalab_launcher.settings import LauncherSettings
from datalab_launcher.templates import CreateRequest
from datalab_launcher.testing import FakeRuntime, request_body

API = "datalab-api-1"


def made(**changes: Any) -> CreateRequest:
    return CreateRequest.model_validate(request_body(**changes))


@pytest.fixture
def launcher(runtime: FakeRuntime, settings: LauncherSettings, clock: ManualClock) -> Launcher:
    return Launcher(runtime, settings, clock)


@pytest.mark.anyio
@pytest.mark.req("NFR-SEC-020")
@pytest.mark.req("T-SBX-12")
async def test_each_task_gets_its_own_internal_network_with_the_api_service_on_it(
    launcher: Launcher, runtime: FakeRuntime
) -> None:
    first = await launcher.create(made())
    second = await launcher.create(made())
    assert first.sandbox_id != second.sandbox_id
    assert sorted(runtime.network_labels) == sorted(
        f"datalab-sandbox-{sandbox}" for sandbox in (first.sandbox_id, second.sandbox_id)
    )
    for sandbox in (first.sandbox_id, second.sandbox_id):
        name = f"datalab-sandbox-{sandbox}"
        # The sandbox is on its own network, which no other sandbox is on; the API service is
        # connected to it under the alias the sandbox calls.
        assert runtime.specs[name]["HostConfig"]["NetworkMode"] == name
        assert runtime.attached[name] == {API: "sandbox-api"}
        assert runtime.network_labels[name]["datalab.sandbox"] == sandbox
        assert runtime.network_labels[name]["datalab.installation"] == "datalab"


@pytest.mark.anyio
@pytest.mark.req("NFR-SEC-020")
async def test_stopping_a_task_disconnects_the_api_service_and_removes_its_network(
    launcher: Launcher, runtime: FakeRuntime
) -> None:
    kept = await launcher.create(made())
    gone = await launcher.create(made())
    await launcher.stop(gone.sandbox_id)
    assert list(runtime.network_labels) == [f"datalab-sandbox-{kept.sandbox_id}"]
    assert runtime.attached == {f"datalab-sandbox-{kept.sandbox_id}": {API: "sandbox-api"}}


@pytest.mark.anyio
@pytest.mark.req("NFR-SEC-020")
async def test_a_parser_keeps_network_none_and_gets_no_network_of_its_own(
    launcher: Launcher, runtime: FakeRuntime
) -> None:
    from datalab_launcher.testing import PARSER

    await launcher.create(made(kind="parser", image=PARSER))
    assert runtime.network_labels == {}


@pytest.mark.anyio
@pytest.mark.req("NFR-SEC-020")
async def test_reaping_removes_the_network_with_the_sandbox_and_a_leftover_one(
    launcher: Launcher, runtime: FakeRuntime, clock: ManualClock
) -> None:
    short = await launcher.create(made(resources={"seconds": 10}))
    clock.advance(11)
    # A network a crash left behind, with no container, labelled as the installation's.
    runtime.create_network(
        "datalab-sandbox-" + "f" * 32,
        {"datalab.sandbox": "f" * 32, "datalab.installation": "datalab"},
    )
    runtime.attached["datalab-sandbox-" + "f" * 32][API] = "sandbox-api"
    assert await launcher.reap() == [(short.sandbox_id, "time_limit")]
    assert runtime.network_labels == {}


@pytest.mark.anyio
@pytest.mark.req("NFR-SEC-020")
async def test_another_installation_is_never_reaped(
    runtime: FakeRuntime, settings: LauncherSettings, clock: ManualClock
) -> None:
    other = dataclasses.replace(settings, installation="other")
    theirs = Launcher(runtime, other, clock)
    ours = Launcher(runtime, settings, clock)
    await theirs.create(made())
    await ours.create(made())
    # Neither process owns the other's sandbox, yet each leaves it alone: they are filtered by
    # the installation's label. A restart of `ours` removes only what carries its label.
    restarted = Launcher(runtime, settings, clock)
    reaped = await restarted.reap()
    assert len(reaped) == 1
    assert len(runtime.specs) == 1
    assert next(iter(runtime.specs.values()))["Labels"]["datalab.installation"] == "other"
    assert len(runtime.network_labels) == 1
    assert len(await theirs.list("ws-1")) == 1
    assert await restarted.list("ws-1") == []


@pytest.mark.anyio
@pytest.mark.req("NFR-SEC-021")
async def test_the_caller_chooses_the_sandbox_id_so_that_its_token_can_name_it(
    launcher: Launcher,
) -> None:
    chosen = "0123456789abcdef0123456789abcdef"
    created = await launcher.create(made(sandbox_id=chosen))
    assert created.sandbox_id == chosen
    # A sandbox that exists is never replaced or removed by a second request for its identifier.
    with pytest.raises(ConflictError):
        await launcher.create(made(sandbox_id=chosen))
    assert (await launcher.status(chosen)).state == "running"


@pytest.mark.anyio
@pytest.mark.req("NFR-SEC-020")
async def test_a_failure_while_connecting_removes_the_container_and_the_network(
    launcher: Launcher, runtime: FakeRuntime, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(network: str, container: str, alias: str) -> None:
        raise OSError("no")

    monkeypatch.setattr(runtime, "connect", broken)
    with pytest.raises(OSError, match="no"):
        await launcher.create(made())
    assert runtime.specs == {}
    assert runtime.network_labels == {}
    assert launcher.owned == set()


@pytest.mark.anyio
@pytest.mark.req("NFR-SEC-020")
async def test_a_failing_cleanup_does_not_hide_the_original_error(
    launcher: Launcher, runtime: FakeRuntime, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*arguments: object) -> None:
        raise RuntimeError("cleanup failed")

    monkeypatch.setattr(runtime, "start", lambda name: (_ for _ in ()).throw(OSError("original")))
    monkeypatch.setattr(runtime, "remove", broken)
    with pytest.raises(OSError, match="original"):
        await launcher.create(made())


@pytest.mark.anyio
@pytest.mark.req("NFR-SEC-020")
async def test_a_cancelled_create_leaves_nothing_running(
    launcher: Launcher, runtime: FakeRuntime, monkeypatch: pytest.MonkeyPatch
) -> None:
    def slow(name: str) -> None:
        raise asyncio.CancelledError

    monkeypatch.setattr(runtime, "start", slow)
    with pytest.raises(asyncio.CancelledError):
        await launcher.create(made())
    assert runtime.specs == {}
    assert runtime.network_labels == {}


@pytest.mark.anyio
@pytest.mark.req("NFR-SEC-020")
async def test_status_tells_a_finished_task_s_exit_and_output(
    launcher: Launcher, runtime: FakeRuntime
) -> None:
    created = await launcher.create(made())
    name = f"datalab-sandbox-{created.sandbox_id}"
    running = await launcher.status(created.sandbox_id)
    assert (running.exit_code, running.output, running.oom_killed) == (None, None, False)
    runtime.state[name].update(status="exited", exit_code=0, output='{"result": "pong"}\n')
    done = await launcher.status(created.sandbox_id)
    assert (done.exit_code, done.output) == (0, '{"result": "pong"}')
    runtime.state[name].update(exit_code=137, oom=True, output="x" * 100_000)
    killed = await launcher.status(created.sandbox_id)
    assert killed.oom_killed is True
    # What a task prints is bounded: the caller reads a result, not a log.
    assert killed.output is not None
    assert len(killed.output) <= 4096


@pytest.mark.anyio
@pytest.mark.req("NFR-SEC-020")
async def test_stopping_a_sandbox_that_was_killed_or_timed_out_names_the_cause(
    launcher: Launcher, runtime: FakeRuntime, clock: ManualClock
) -> None:
    killed = await launcher.create(made())
    runtime.state[f"datalab-sandbox-{killed.sandbox_id}"].update(status="exited", oom=True)
    assert (await launcher.stop(killed.sandbox_id)).reason == "resource_limit"
    late = await launcher.create(made(resources={"seconds": 5}))
    clock.advance(5)
    assert (await launcher.stop(late.sandbox_id)).reason == "time_limit"
    asked = await launcher.create(made())
    assert (await launcher.stop(asked.sandbox_id)).reason == "requested"


@pytest.mark.anyio
@pytest.mark.req("NFR-SEC-020")
async def test_a_create_whose_container_vanished_is_a_clean_error(
    launcher: Launcher, runtime: FakeRuntime, monkeypatch: pytest.MonkeyPatch
) -> None:
    from datalab_launcher.runtime import RuntimeFailureError

    real = runtime.get
    calls = []

    def vanishing(name: str) -> Any:
        calls.append(name)
        return None if len(calls) > 1 else real(name)

    monkeypatch.setattr(runtime, "get", vanishing)
    with pytest.raises(RuntimeFailureError):
        await launcher.create(made())
    assert launcher.owned == set()
    assert runtime.network_labels == {}


@pytest.mark.req("NFR-SEC-020")
def test_the_settings_name_the_installation_the_api_container_and_the_listener_port() -> None:
    from datalab_common import config
    from datalab_launcher.testing import environment

    found = config.load(LauncherSettings, environment())
    assert (found.installation, found.api_container, found.listener_port) == (
        "datalab",
        "datalab-api-1",
        8090,
    )
    for name, value in (
        ("DL_LAUNCHER_INSTALLATION", "a b"),
        ("DL_LAUNCHER_API_CONTAINER", "x/y"),
        ("DL_LAUNCHER_LISTENER_PORT", "0"),
    ):
        with pytest.raises(config.ConfigurationError, match=name):
            config.load(LauncherSettings, environment(**{name: value}))
