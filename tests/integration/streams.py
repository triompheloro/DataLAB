# SPDX-License-Identifier: AGPL-3.0-or-later
"""Stands for Valkey's stream and sorted-set commands that the event channel uses, as the
rate-limit tests stand for its counters. Entry identifiers come from the test's clock; the
stack test of WP-M1-26 runs the same channel on the real Valkey."""

import asyncio
from collections.abc import Mapping
from typing import Any

from datalab_common.clock import Clock
from datalab_common.events import entry_key

# datalab: internal-network — the deployment's Valkey (its errors only)
from valkey.exceptions import ConnectionError as ValkeyConnectionError

Entry = tuple[bytes, dict[bytes, bytes]]


def _key(entry_id: str | bytes) -> tuple[int, int]:
    text = entry_id.decode() if isinstance(entry_id, bytes) else entry_id
    found = entry_key(text)
    assert found is not None, text
    return found


class MemoryValkey:
    def __init__(self, clock: Clock) -> None:
        self.clock = clock
        self.streams: dict[str, list[Entry]] = {}
        self.sets: dict[str, dict[str, float]] = {}
        self.answering = True
        self._last = (0, -1)
        self._added = asyncio.Event()

    async def _up(self) -> None:
        # A real command waits for the network: a cancellation can land here.
        await asyncio.sleep(0)
        if not self.answering:
            raise ValkeyConnectionError("no answer")

    def restart(self) -> None:
        """Valkey restarted: nothing it held is left."""
        self.streams.clear()
        self.sets.clear()

    async def xadd(self, name: str, fields: Mapping[str, str]) -> bytes:
        await self._up()
        milliseconds = int(self.clock.now().timestamp() * 1000)
        found = (
            (milliseconds, 0)
            if milliseconds > self._last[0]
            else (self._last[0], self._last[1] + 1)
        )
        self._last = found
        entry_id = f"{found[0]}-{found[1]}".encode()
        encoded = {key.encode(): value.encode() for key, value in fields.items()}
        self.streams.setdefault(name, []).append((entry_id, encoded))
        self._added.set()
        self._added = asyncio.Event()
        return entry_id

    async def xtrim(self, name: str, *, minid: str, approximate: bool) -> int:
        await self._up()
        assert not approximate
        kept = [entry for entry in self.streams.get(name, []) if _key(entry[0]) >= _key(minid)]
        removed = len(self.streams.get(name, [])) - len(kept)
        if name in self.streams:
            self.streams[name] = kept
        return removed

    async def expire(self, name: str, time: int) -> bool:
        await self._up()
        assert 0 < time <= 3600
        return name in self.streams or name in self.sets

    async def xrevrange(self, name: str, *, count: int) -> list[Entry]:
        await self._up()
        return list(reversed(self.streams.get(name, [])))[:count]

    async def xrange(self, name: str, *, min: str, max: str, count: int) -> list[Entry]:
        await self._up()
        found = [e for e in self.streams.get(name, []) if _key(min) <= _key(e[0]) <= _key(max)]
        return found[:count]

    async def xread(self, streams: Mapping[str, str], *, count: int, block: int) -> Any:
        await self._up()
        ((name, after),) = streams.items()

        def after_it() -> list[Entry]:
            return [e for e in self.streams.get(name, []) if _key(e[0]) > _key(after)][:count]

        found = after_it()
        if not found:
            added = self._added
            try:
                await asyncio.wait_for(added.wait(), block / 1000)
            except TimeoutError:
                return []
            await self._up()
            found = after_it()
        return [[name.encode(), found]] if found else []

    async def zadd(self, name: str, mapping: Mapping[str, float]) -> int:
        await self._up()
        self.sets.setdefault(name, {}).update(mapping)
        return len(mapping)

    async def zremrangebyscore(self, name: str, min: float, max: float) -> int:
        await self._up()
        held = self.sets.get(name, {})
        gone = [member for member, score in held.items() if min <= score <= max]
        for member in gone:
            del held[member]
        return len(gone)

    async def zcard(self, name: str) -> int:
        await self._up()
        return len(self.sets.get(name, {}))

    async def zrem(self, name: str, *values: str) -> int:
        await self._up()
        held = self.sets.get(name, {})
        return sum(1 for value in values if held.pop(value, None) is not None)
