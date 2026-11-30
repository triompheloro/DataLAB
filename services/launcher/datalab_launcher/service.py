# SPDX-License-Identifier: AGPL-3.0-or-later
"""The launcher's four operations and the reaping of sandboxes (sandbox.md, "Launcher").

A sandbox belongs to the process that created it: after a restart, a labelled container that this
process did not create has no owner and is removed. Sandboxes past their time limit, and those the
engine killed for memory, are removed too, each with the reason an audit event will carry
(`time_limit`, `resource_limit`, `orphaned`, or `requested` for a stop asked for).

A task sandbox has a network of its own, with the API service connected to it and nothing else
(#185, decision 6); it is removed with the sandbox, or by the reaper when a crash left it. Every
label filter also matches the installation, so that another installation sharing the container
engine, or a test run, never has its sandboxes reaped (decision 7). The caller reads how a task
ended from `status`, which is how the launcher reports reaping to it.
"""

import asyncio
import contextlib
import uuid
from collections.abc import Sequence
from typing import Final, Literal

from datalab_common.clock import Clock
from datalab_common.errors import ConflictError, NotFoundError
from datalab_common.logs import get_logger
from pydantic import BaseModel

from datalab_launcher.runtime import Container, Runtime, RuntimeFailureError
from datalab_launcher.settings import LauncherSettings
from datalab_launcher.templates import (
    API_ALIAS,
    INSTALLATION,
    LABEL,
    PREFIX,
    CreateRequest,
    build,
    network_name,
)

log = get_logger(__name__)
REAP_SECONDS: Final = 5.0
# Stopped sandboxes remembered, so that a caller asking after one is told why it ended.
REMEMBERED: Final = 256
# The most of a finished task's output that status returns.
OUTPUT_CHARACTERS: Final = 4096

Reason = Literal["requested", "time_limit", "resource_limit", "orphaned"]
Reaped = list[tuple[str, Reason]]


class SandboxStatus(BaseModel):
    sandbox_id: str
    kind: str
    state: str
    isolation: str
    workspace_id: str
    user_id: str
    object_id: str
    reason: Reason | None = None
    cpu_seconds: float = 0.0
    peak_memory_bytes: int = 0
    # How a finished task ended, for its caller: the exit code, whether the engine killed it for
    # memory, and the end of what it printed (a result is one short line).
    exit_code: int | None = None
    oom_killed: bool = False
    # Where the sandbox's calls come from: the listener accepts its token from here only.
    address: str | None = None
    output: str | None = None


class Launcher:
    def __init__(self, runtime: Runtime, settings: LauncherSettings, clock: Clock) -> None:
        self.runtime = runtime
        self.settings = settings
        self.clock = clock
        self.owned: set[str] = set()
        self._ended: dict[str, SandboxStatus] = {}
        self._peaks: dict[str, int] = {}
        self._installation = f"{INSTALLATION}={settings.installation}"

    @property
    def _filters(self) -> list[str]:
        """Every label filter: a sandbox, of this installation."""
        return [LABEL, self._installation]

    def _describe(self, container: Container, usage: tuple[float, int] | None) -> SandboxStatus:
        sandbox_id = container.labels[LABEL]
        cpu, memory = usage or (0.0, 0)
        peak = self._peaks[sandbox_id] = max(self._peaks.get(sandbox_id, 0), memory)
        return SandboxStatus(
            sandbox_id=sandbox_id,
            kind=container.labels["datalab.kind"],
            state=container.status,
            isolation=self.settings.runtime,
            workspace_id=container.labels["datalab.workspace"],
            user_id=container.labels["datalab.user"],
            object_id=container.labels["datalab.object"],
            cpu_seconds=cpu,
            peak_memory_bytes=peak,
            exit_code=container.exit_code,
            oom_killed=container.oom_killed,
            address=container.address,
        )

    async def create(self, request: CreateRequest) -> SandboxStatus:
        sandbox_id = request.sandbox_id or uuid.uuid4().hex
        name = PREFIX + sandbox_id
        spec = build(request, sandbox_id, self.settings, self.clock.now().timestamp())
        # Never replace, or remove on a failure, a sandbox that exists under this identifier.
        existing = await asyncio.to_thread(self.runtime.get, name)
        if sandbox_id in self.owned or existing is not None:
            raise ConflictError("a sandbox with this identifier exists")
        # Owned before the container exists: the reaper runs between these calls and must not
        # take a sandbox that is still being started for an orphan.
        self.owned.add(sandbox_id)
        try:
            if request.kind == "task":
                labels = {LABEL: sandbox_id, INSTALLATION: self.settings.installation}
                await asyncio.to_thread(
                    self.runtime.create_network, network_name(sandbox_id), labels
                )
            await asyncio.to_thread(self.runtime.create, name, spec)
            if request.kind == "task":
                await asyncio.to_thread(
                    self.runtime.connect,
                    network_name(sandbox_id),
                    self.settings.api_container,
                    API_ALIAS,
                )
            await asyncio.to_thread(self.runtime.start, name)
            container = await asyncio.to_thread(self.runtime.get, name)
        except BaseException:
            # Also a cancelled call: nothing of a sandbox that was never returned stays behind.
            self.owned.discard(sandbox_id)
            await asyncio.shield(self._clean_up(sandbox_id))
            raise
        if container is None:  # the engine lost it between the start and now
            self.owned.discard(sandbox_id)
            await self._clean_up(sandbox_id)
            raise RuntimeFailureError("the sandbox is gone")
        return self._describe(container, None)

    async def _clean_up(self, sandbox_id: str) -> None:
        """Remove the container and the network; a failure here never hides the first error."""
        for step, argument in (
            (self.runtime.remove, PREFIX + sandbox_id),
            (self._release, sandbox_id),
        ):
            try:
                await asyncio.to_thread(step, argument)
            except Exception as error:  # the reaper tries again
                log.warning("sandbox.cleanup_failed", "Cleanup failed", error=error)

    def _release(self, sandbox_id: str) -> None:
        """Disconnect the API service from the sandbox's network, and remove the network."""
        network = network_name(sandbox_id)
        self.runtime.disconnect(network, self.settings.api_container)
        self.runtime.remove_network(network)

    async def status(self, sandbox_id: str) -> SandboxStatus:
        container = await asyncio.to_thread(self.runtime.get, PREFIX + sandbox_id)
        if container is None:
            if sandbox_id in self._ended:
                return self._ended[sandbox_id]
            raise NotFoundError("no such sandbox")
        usage = await asyncio.to_thread(self.runtime.usage, container.name)
        found = self._describe(container, usage)
        if container.status != "exited":
            return found
        output = await asyncio.to_thread(self.runtime.logs, container.name)
        return found.model_copy(update={"output": output.strip()[-OUTPUT_CHARACTERS:]})

    async def stop(self, sandbox_id: str, reason: Reason = "requested") -> SandboxStatus:
        """Remove the sandbox; stopping one that has ended returns the record of how it ended."""
        container = await asyncio.to_thread(self.runtime.get, PREFIX + sandbox_id)
        if container is None:
            if sandbox_id in self._ended:
                return self._ended[sandbox_id]
            raise NotFoundError("no such sandbox")
        usage = await asyncio.to_thread(self.runtime.usage, container.name)
        if reason == "requested":
            # Asked to stop what had already been killed for memory or had run out of time: the
            # reason is the cause, not the request.
            if container.oom_killed:
                reason = "resource_limit"
            elif self.clock.now().timestamp() >= float(container.labels["datalab.expires"]):
                reason = "time_limit"
        ended = self._describe(container, usage).model_copy(
            update={"state": "stopped", "reason": reason}
        )
        await asyncio.to_thread(self.runtime.remove, container.name)
        await self._clean_up_network(sandbox_id)
        self.owned.discard(sandbox_id)
        self._peaks.pop(sandbox_id, None)
        self._ended[sandbox_id] = ended
        while len(self._ended) > REMEMBERED:
            del self._ended[next(iter(self._ended))]
        return ended

    async def list(self, workspace_id: str) -> Sequence[SandboxStatus]:
        found = await asyncio.to_thread(self.runtime.containers, self._filters)
        return [
            self._describe(container, None)
            for container in found
            if container.labels.get("datalab.workspace") == workspace_id
        ]

    async def reap(self) -> Reaped:
        """Remove what has no owner, is past its time limit or was killed for memory."""
        now = self.clock.now().timestamp()
        reaped: Reaped = []
        for container in await asyncio.to_thread(self.runtime.containers, self._filters):
            sandbox_id = container.labels[LABEL]
            reason: Reason | None = None
            if sandbox_id not in self.owned:
                reason = "orphaned"
            elif now >= float(container.labels["datalab.expires"]):
                reason = "time_limit"
            else:
                found = await asyncio.to_thread(self.runtime.get, container.name)
                reason = "resource_limit" if found and found.oom_killed else None
            if reason is not None:
                with contextlib.suppress(NotFoundError):
                    await self.stop(sandbox_id, reason)
                    reaped.append((sandbox_id, reason))
        await self._sweep_networks()
        return reaped

    async def _clean_up_network(self, sandbox_id: str) -> None:
        try:
            await asyncio.to_thread(self._release, sandbox_id)
        except Exception as error:  # the sweep of the reaper removes it later
            log.warning("sandbox.network_not_removed", "Network not removed", error=error)

    async def _sweep_networks(self) -> None:
        """Remove the networks of this installation whose sandbox is gone (after a crash)."""
        alive = {
            c.labels[LABEL] for c in await asyncio.to_thread(self.runtime.containers, self._filters)
        }
        for network in await asyncio.to_thread(self.runtime.networks, self._filters):
            sandbox_id = network.labels.get(LABEL, "")
            if sandbox_id not in alive and sandbox_id not in self.owned:
                await self._clean_up_network(sandbox_id)

    async def reap_forever(self, seconds: float = REAP_SECONDS) -> None:
        while True:
            try:
                for sandbox_id, reason in await self.reap():
                    log.info(
                        "sandbox.reaped", "Sandbox removed", sandbox_id=sandbox_id, reason=reason
                    )
            except Exception as error:  # the engine may be restarting: try again
                log.warning("sandbox.reap_failed", "Reaping failed", error=error)
            await asyncio.sleep(seconds)
