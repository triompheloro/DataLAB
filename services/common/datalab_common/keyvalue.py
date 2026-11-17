# SPDX-License-Identifier: AGPL-3.0-or-later
"""Valkey access for disposable state (ADR-0005): result cache, rate limits, presence.

Every key is namespaced `datalab:<namespace>:<name>`, and every write carries a time-to-live, so
that nothing in Valkey outlives its use: losing Valkey loses nothing.
"""

import re
from collections.abc import Awaitable
from typing import Any, Final, Protocol, cast

PREFIX: Final = "datalab"
NAMESPACE = re.compile(r"[a-z][a-z0-9_]{0,39}")
NAME = re.compile(r"[\x21-\x7e]{1,512}")
MAX_TTL_SECONDS: Final = 7 * 24 * 3600


# Any: the Valkey client types its commands as returning "an awaitable or a value", because one
# class serves synchronous and asynchronous use; the asynchronous client always returns awaitables.
Reply = Awaitable[Any] | Any


class Client(Protocol):
    """The part of `valkey.asyncio.Valkey` the store uses."""

    def set(self, name: str, value: bytes, *, ex: int, nx: bool = ...) -> Reply: ...
    def get(self, name: str) -> Reply: ...
    def delete(self, *names: str) -> Reply: ...
    def incr(self, name: str) -> Reply: ...
    def expire(self, name: str, time: int, *, nx: bool = ...) -> Reply: ...


class KeyValueStore:
    def __init__(self, client: Client, namespace: str) -> None:
        if not NAMESPACE.fullmatch(namespace):
            raise ValueError("a namespace is lower case letters, digits and '_'")
        self._client = client
        self._namespace = namespace

    def key(self, name: str) -> str:
        if not NAME.fullmatch(name):
            raise ValueError("a key name is 1 to 512 printable characters without spaces")
        return f"{PREFIX}:{self._namespace}:{name}"

    @staticmethod
    def _check_ttl(ttl_seconds: int) -> int:
        if isinstance(ttl_seconds, bool) or not isinstance(ttl_seconds, int):
            raise TypeError("a time-to-live is a whole number of seconds")
        if not 1 <= ttl_seconds <= MAX_TTL_SECONDS:
            raise ValueError("a time-to-live is from 1 second to 7 days")
        return ttl_seconds

    async def set(self, name: str, value: bytes, *, ttl_seconds: int) -> None:
        await self._client.set(self.key(name), value, ex=self._check_ttl(ttl_seconds))

    async def get(self, name: str) -> bytes | None:
        return cast("bytes | None", await self._client.get(self.key(name)))

    async def delete(self, name: str) -> None:
        await self._client.delete(self.key(name))

    async def increment(self, name: str, *, ttl_seconds: int) -> int:
        """Add one to a counter; the time-to-live starts with the counter's first increment."""
        ttl = self._check_ttl(ttl_seconds)
        key = self.key(name)
        # The counter is created with its time-to-live; the final EXPIRE NX covers a counter that
        # expired between the two first calls and was recreated by INCR without one.
        await self._client.set(key, b"0", ex=ttl, nx=True)
        count = int(await self._client.incr(key))
        await self._client.expire(key, ttl, nx=True)
        return count
