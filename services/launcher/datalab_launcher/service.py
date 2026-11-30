# SPDX-License-Identifier: AGPL-3.0-or-later
"""The launcher's four operations and the reaping of sandboxes (sandbox.md, "Launcher").

A sandbox belongs to the process that created it: after a restart, a labelled container that this
process did not create has no owner and is removed. Sandboxes past their time limit, and those the
engine killed for memory, are removed too, each with the reason an audit event will carry
(`time_limit`, `resource_limit`, `orphaned`, or `requested` for a stop asked for).
"""

import asyncio
import contextlib
import uuid
from collections.abc import Sequence
from typing import Final, Literal

from datalab_common.clock import Clock
from datalab_common.errors import NotFoundError
from datalab_common.logs import get_logger
from pydantic import BaseModel

from datalab_launcher.runtime import Container, Runtime
from datalab_launcher.settings import LauncherSettings
from datalab_launcher.templates import CreateRequest, build

log = get_logger(__name__)
LABEL: Final = "datalab.sandbox"
PREFIX: Final = "datalab-sandbox-"
REAP_SECONDS: Final = 5.0
# Stopped sandboxes remembered, so that a caller asking after one is told why it ended.
REMEMBERED: Final = 256

Reason = Literal["requested", "time_limit", "resource_limit", "orphaned"]
Reaped = list[tuple[str, Reason]]


class SandboxStatus(BaseModel):
    sandbox_id: str
    kind: str
    state: str
    isolation: str
    workspace_id: str
    object_id: str
    reason: Reason | None = None
    cpu_seconds: float = 0.0
    peak_memory_bytes: int = 0


class Launcher:
    def __init__(self, runtime: Runtime, settings: LauncherSettings, clock: Clock) -> None:
        self.runtime = runtime
        self.settings = settings
        self.clock = clock
        self.owned: set[str] = set()
        self._ended: dict[str, SandboxStatus] = {}
        self._peaks: dict[str, int] = {}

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
            object_id=container.labels["datalab.object"],
            cpu_seconds=cpu,
            peak_memory_bytes=peak,
        )

    async def create(self, request: CreateRequest) -> SandboxStatus:
        sandbox_id = uuid.uuid4().hex
        name = PREFIX + sandbox_id
        spec = build(request, sandbox_id, self.settings, self.clock.now().timestamp())
        # Owned before the container exists: the reaper runs between these calls and must not
        # take a sandbox that is still being started for an orphan.
        self.owned.add(sandbox_id)
        try:
            await asyncio.to_thread(self.runtime.create, name, spec)
            await asyncio.to_thread(self.runtime.start, name)
        except Exception:
            self.owned.discard(sandbox_id)
            await asyncio.to_thread(self.runtime.remove, name)
            raise
        container = await asyncio.to_thread(self.runtime.get, name)
        assert container is not None  # noqa: S101 - it was created above
        return self._describe(container, None)

    async def status(self, sandbox_id: str) -> SandboxStatus:
        container = await asyncio.to_thread(self.runtime.get, PREFIX + sandbox_id)
        if container is None:
            if sandbox_id in self._ended:
                return self._ended[sandbox_id]
            raise NotFoundError("no such sandbox")
        usage = await asyncio.to_thread(self.runtime.usage, container.name)
        return self._describe(container, usage)

    async def stop(self, sandbox_id: str, reason: Reason = "requested") -> SandboxStatus:
        """Remove the sandbox; stopping one that has ended returns the record of how it ended."""
        container = await asyncio.to_thread(self.runtime.get, PREFIX + sandbox_id)
        if container is None:
            if sandbox_id in self._ended:
                return self._ended[sandbox_id]
            raise NotFoundError("no such sandbox")
        usage = await asyncio.to_thread(self.runtime.usage, container.name)
        ended = self._describe(container, usage).model_copy(
            update={"state": "stopped", "reason": reason}
        )
        await asyncio.to_thread(self.runtime.remove, container.name)
        self.owned.discard(sandbox_id)
        self._peaks.pop(sandbox_id, None)
        self._ended[sandbox_id] = ended
        while len(self._ended) > REMEMBERED:
            del self._ended[next(iter(self._ended))]
        return ended

    async def list(self, workspace_id: str) -> Sequence[SandboxStatus]:
        found = await asyncio.to_thread(self.runtime.containers, LABEL)
        return [
            self._describe(container, None)
            for container in found
            if container.labels.get("datalab.workspace") == workspace_id
        ]

    async def reap(self) -> Reaped:
        """Remove what has no owner, is past its time limit or was killed for memory."""
        now = self.clock.now().timestamp()
        reaped: Reaped = []
        for container in await asyncio.to_thread(self.runtime.containers, LABEL):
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
        return reaped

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
