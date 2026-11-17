# SPDX-License-Identifier: AGPL-3.0-or-later
"""Valkey store (WP-M1-04, acceptance criterion 6)."""

import pytest
from datalab_common.keyvalue import KeyValueStore


class Recording:
    """Stands for a Valkey client and records the commands it receives."""

    def __init__(self) -> None:
        self.data: dict[str, bytes] = {}
        self.ttl: dict[str, int] = {}
        self.commands: list[tuple[object, ...]] = []

    async def set(self, name: str, value: bytes, *, ex: int, nx: bool = False) -> object:
        self.commands.append(("set", name, ex, nx))
        if nx and name in self.data:
            return None
        self.data[name], self.ttl[name] = value, ex
        return True

    async def get(self, name: str) -> bytes | None:
        return self.data.get(name)

    async def delete(self, *names: str) -> int:
        return sum(self.data.pop(name, None) is not None for name in names)

    async def incr(self, name: str) -> int:
        self.data[name] = str(int(self.data.get(name, b"0")) + 1).encode()
        return int(self.data[name])

    async def expire(self, name: str, time: int, *, nx: bool = False) -> bool:
        self.commands.append(("expire", name, time, nx))
        if nx and name in self.ttl:
            return False
        self.ttl[name] = time
        return True


pytestmark = pytest.mark.anyio


async def test_keys_are_namespaced_and_writes_carry_a_time_to_live() -> None:
    client = Recording()
    store = KeyValueStore(client, "results")
    await store.set("abc", b"value", ttl_seconds=60)
    assert client.data == {"datalab:results:abc": b"value"}
    assert client.ttl == {"datalab:results:abc": 60}
    assert await store.get("abc") == b"value"
    await store.delete("abc")
    assert await store.get("abc") is None


@pytest.mark.parametrize("ttl", [0, -5, 7 * 24 * 3600 + 1])
async def test_a_write_without_a_usable_time_to_live_is_refused(ttl: int) -> None:
    client = Recording()
    store = KeyValueStore(client, "results")
    with pytest.raises(ValueError, match="time-to-live"):
        await store.set("abc", b"value", ttl_seconds=ttl)
    with pytest.raises(ValueError, match="time-to-live"):
        await store.increment("abc", ttl_seconds=ttl)
    assert client.commands == []


@pytest.mark.parametrize("ttl", [None, 1.5, True, "60"])
async def test_a_time_to_live_must_be_whole_seconds(ttl: object) -> None:
    store = KeyValueStore(Recording(), "results")
    with pytest.raises(TypeError, match="whole number"):
        await store.set("abc", b"value", ttl_seconds=ttl)  # type: ignore[arg-type]  # the refused cases


async def test_a_counter_is_created_with_its_time_to_live() -> None:
    client = Recording()
    store = KeyValueStore(client, "rate_limit")
    assert await store.increment("user-1", ttl_seconds=60) == 1
    assert await store.increment("user-1", ttl_seconds=60) == 2
    assert client.ttl == {"datalab:rate_limit:user-1": 60}
    assert client.commands[0] == ("set", "datalab:rate_limit:user-1", 60, True)


@pytest.mark.parametrize("namespace", ["", "Upper", "with:colon", "1digit", "a" * 41])
def test_a_namespace_outside_the_pattern_is_refused(namespace: str) -> None:
    with pytest.raises(ValueError, match="namespace"):
        KeyValueStore(Recording(), namespace)


@pytest.mark.parametrize("name", ["", "with space", "new\nline", "x" * 513])
async def test_a_key_name_outside_the_pattern_is_refused(name: str) -> None:
    with pytest.raises(ValueError, match="key name"):
        await KeyValueStore(Recording(), "results").get(name)


async def test_the_valkey_client_fits_the_store() -> None:
    from valkey.asyncio import Valkey

    client = Valkey(host="127.0.0.1", port=1)  # never connected: commands are not sent
    store = KeyValueStore(client, "results")
    assert store.key("abc") == "datalab:results:abc"
    await client.aclose()
