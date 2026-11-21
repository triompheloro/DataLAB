# SPDX-License-Identifier: AGPL-3.0-or-later
"""The server event channel on the installed stack's Valkey (WP-M1-26; realtime.md, "Delivery
(#86)"). The integration tests stand for Valkey's commands; here the same channel runs inside
the API container, over its TLS connection with its password, against the real server."""

import pytest
from datalab_common.testing_stack import Stack

SCRIPT = """
import asyncio, uuid
from datalab_common import config
from datalab_common.clock import SystemClock
from datalab_common.events import Audience, Channel, Event
from datalab_api.auth import service as auth
from datalab_api.settings import ApiSettings


async def main():
    settings = config.load(ApiSettings)
    secret = config.read_secret(settings.secrets_path, auth.VALKEY_CREDENTIAL_FILE)
    client = auth.valkey_client(settings, secret)
    channel = Channel(client, SystemClock())
    before = await channel.newest() or "0-0"
    session = uuid.uuid4()
    for reason in ("one", "two"):
        event = Event("session.ended", {"reason": reason}, (Audience.of_sessions(session),))
        await channel.publish(event)
    found, _position = await channel.read(before, block_ms=100)
    mine = [item for item in found if session in item.event.audiences[0].sessions]
    assert [item.event.data["reason"] for item in mine] == ["one", "two"], mine
    assert not channel.expired(mine[0].id)
    assert await channel.holds(mine[0].id)
    assert not await channel.holds("1-0")
    again, position = await channel.read(mine[0].id, block_ms=100)
    assert [item.id for item in again] == [mine[1].id], again
    assert position == mine[1].id
    assert await channel.read(mine[1].id, block_ms=50) == ([], mine[1].id)
    user = uuid.uuid4()
    assert all([await channel.open_stream(user, f"tab-{index}") for index in range(5)])
    assert not await channel.open_stream(user, "tab-5")
    await channel.close_stream(user, "tab-0")
    assert await channel.open_stream(user, "tab-6")
    await client.aclose()
    print("channel ok")


asyncio.run(main())
"""


@pytest.mark.req("T-NET-07")
def test_on_the_stack_events_are_published_replayed_and_streams_counted_in_valkey(
    stack: Stack,
) -> None:
    found = stack.compose("exec", "-T", "api", "python", "-c", SCRIPT)
    assert "channel ok" in found.stdout, found.stdout + found.stderr
