# SPDX-License-Identifier: AGPL-3.0-or-later
"""Create, stop, status, list and reaping (NFR-SEC-020, NFR-REL-002, T-LCH-01)."""

import asyncio
from typing import Any

import pytest
from datalab_common.clock import ManualClock
from datalab_common.errors import NotFoundError, ValidationFailedError
from datalab_launcher.service import Launcher, Reaped
from datalab_launcher.settings import LauncherSettings
from datalab_launcher.templates import CreateRequest
from datalab_launcher.testing import PARSER, FakeRuntime, request_body


def made(body: dict[str, object]) -> CreateRequest:
    return CreateRequest.model_validate(body)


@pytest.fixture
def launcher(runtime: FakeRuntime, settings: LauncherSettings, clock: ManualClock) -> Launcher:
    return Launcher(runtime, settings, clock)


@pytest.mark.anyio
@pytest.mark.req("NFR-SEC-020")
async def test_create_starts_a_container_and_status_reports_usage(
    launcher: Launcher, runtime: FakeRuntime
) -> None:
    created = await launcher.create(made(request_body()))
    name = f"datalab-sandbox-{created.sandbox_id}"
    assert runtime.state[name]["status"] == "running"
    runtime.state[name].update(cpu=1.5, memory=1000)
    first = await launcher.status(created.sandbox_id)
    runtime.state[name].update(cpu=2.5, memory=400)
    second = await launcher.status(created.sandbox_id)
    assert (first.state, first.cpu_seconds, first.peak_memory_bytes) == ("running", 1.5, 1000)
    # The peak is the highest value seen, not the latest.
    assert (second.cpu_seconds, second.peak_memory_bytes) == (2.5, 1000)


@pytest.mark.anyio
@pytest.mark.req("T-LCH-03")
async def test_an_unregistered_image_creates_nothing(
    launcher: Launcher, runtime: FakeRuntime
) -> None:
    with pytest.raises(ValidationFailedError):
        await launcher.create(made(request_body(image="sha256:" + "e" * 64)))
    with pytest.raises(ValidationFailedError):
        await launcher.create(made(request_body(image=PARSER)))
    assert runtime.specs == {}


@pytest.mark.anyio
@pytest.mark.req("NFR-SEC-020")
async def test_stop_removes_the_container_and_status_remembers_why(
    launcher: Launcher, runtime: FakeRuntime
) -> None:
    created = await launcher.create(made(request_body()))
    stopped = await launcher.stop(created.sandbox_id)
    assert (stopped.state, stopped.reason) == ("stopped", "requested")
    assert runtime.specs == {}
    assert (await launcher.status(created.sandbox_id)).reason == "requested"
    # Stopping again changes nothing.
    assert (await launcher.stop(created.sandbox_id)).reason == "requested"


@pytest.mark.anyio
async def test_an_unknown_sandbox_is_not_found(launcher: Launcher) -> None:
    for call in (launcher.status, launcher.stop):
        with pytest.raises(NotFoundError):
            await call("f" * 32)


@pytest.mark.anyio
@pytest.mark.req("NFR-SEC-020")
async def test_list_returns_the_sandboxes_of_one_workspace_only(launcher: Launcher) -> None:
    mine = await launcher.create(made(request_body()))
    await launcher.create(made(request_body(workspace_id="ws-2")))
    listed = await launcher.list("ws-1")
    assert [item.sandbox_id for item in listed] == [mine.sandbox_id]
    assert listed[0].kind == "task"


@pytest.mark.anyio
@pytest.mark.req("NFR-REL-002")
async def test_a_sandbox_past_its_time_limit_is_removed_and_others_are_not(
    launcher: Launcher, runtime: FakeRuntime, clock: ManualClock
) -> None:
    short = await launcher.create(made(request_body(resources={"seconds": 10})))
    long = await launcher.create(made(request_body()))
    clock.advance(11)
    assert await launcher.reap() == [(short.sandbox_id, "time_limit")]
    assert list(runtime.specs) == [f"datalab-sandbox-{long.sandbox_id}"]
    assert (await launcher.status(short.sandbox_id)).reason == "time_limit"


@pytest.mark.anyio
@pytest.mark.req("NFR-REL-002")
async def test_a_sandbox_killed_for_memory_is_removed_with_its_reason(
    launcher: Launcher, runtime: FakeRuntime
) -> None:
    created = await launcher.create(made(request_body()))
    runtime.state[f"datalab-sandbox-{created.sandbox_id}"].update(status="exited", oom=True)
    assert await launcher.reap() == [(created.sandbox_id, "resource_limit")]


@pytest.mark.anyio
@pytest.mark.req("NFR-SEC-020")
async def test_a_finished_task_is_kept_until_its_caller_stops_it(
    launcher: Launcher, runtime: FakeRuntime
) -> None:
    created = await launcher.create(made(request_body()))
    runtime.state[f"datalab-sandbox-{created.sandbox_id}"]["status"] = "exited"
    assert await launcher.reap() == []
    assert (await launcher.status(created.sandbox_id)).state == "exited"


@pytest.mark.anyio
@pytest.mark.req("NFR-SEC-020")
async def test_after_a_restart_sandboxes_without_an_owner_are_removed(
    runtime: FakeRuntime, settings: LauncherSettings, clock: ManualClock
) -> None:
    before = Launcher(runtime, settings, clock)
    first = await before.create(made(request_body()))
    second = await before.create(made(request_body()))
    runtime.specs["unrelated"] = {"Labels": {}}  # not a sandbox: left alone
    runtime.state["unrelated"] = {"status": "running", "oom": False}
    after = Launcher(runtime, settings, clock)
    removed = await after.reap()
    assert sorted(removed) == sorted(
        [(first.sandbox_id, "orphaned"), (second.sandbox_id, "orphaned")]
    )
    assert list(runtime.specs) == ["unrelated"]
    # The new process created one itself afterwards: that one has an owner.
    third = await after.create(made(request_body()))
    assert await after.reap() == []
    assert (await after.status(third.sandbox_id)).state == "running"


@pytest.mark.anyio
async def test_a_failure_to_start_leaves_no_container(
    launcher: Launcher, runtime: FakeRuntime, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(name: str) -> None:
        raise OSError("no")

    monkeypatch.setattr(runtime, "start", broken)
    with pytest.raises(OSError, match="no"):
        await launcher.create(made(request_body()))
    assert runtime.specs == {}


@pytest.mark.anyio
async def test_the_record_of_ended_sandboxes_is_bounded(
    launcher: Launcher,
) -> None:
    ids = []
    for _ in range(300):
        created = await launcher.create(made(request_body()))
        await launcher.stop(created.sandbox_id)
        ids.append(created.sandbox_id)
    with pytest.raises(NotFoundError):
        await launcher.status(ids[0])
    assert (await launcher.status(ids[-1])).state == "stopped"


class ReapingRuntime(FakeRuntime):
    """A runtime whose creation or start lets the reaper run, as a thread switch would."""

    launcher: Launcher
    during: str
    seen: Reaped

    def create(self, name: str, spec: dict[str, Any]) -> None:
        super().create(name, spec)
        if self.during == "create":
            self.seen = asyncio.run(self.launcher.reap())
        if self.during == "fail":
            raise OSError("no")

    def start(self, name: str) -> None:
        if self.during == "start":
            self.seen = asyncio.run(self.launcher.reap())
        super().start(name)


@pytest.mark.anyio
@pytest.mark.req("NFR-SEC-020")
@pytest.mark.parametrize("during", ["create", "start"])
async def test_a_sandbox_being_started_is_not_reaped_as_an_orphan(
    settings: LauncherSettings, clock: ManualClock, during: str
) -> None:
    runtime = ReapingRuntime()
    runtime.launcher, runtime.during, runtime.seen = Launcher(runtime, settings, clock), during, []
    created = await runtime.launcher.create(made(request_body()))
    assert runtime.seen == []
    assert (await runtime.launcher.status(created.sandbox_id)).state == "running"


@pytest.mark.anyio
@pytest.mark.req("NFR-SEC-020")
async def test_a_failed_create_leaves_nothing_owned_or_running(
    settings: LauncherSettings, clock: ManualClock
) -> None:
    runtime = ReapingRuntime()
    runtime.launcher, runtime.during, runtime.seen = Launcher(runtime, settings, clock), "fail", []
    with pytest.raises(OSError, match="no"):
        await runtime.launcher.create(made(request_body()))
    assert runtime.launcher.owned == set()
    assert runtime.specs == {}
