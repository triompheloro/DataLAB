# SPDX-License-Identifier: AGPL-3.0-or-later
"""Server events (WP-M1-26; realtime.md, "Server events" and "Delivery (#86)").

The audiences' checks come first (tests first, core area): an event reaches a tab only when it
is for that tab's user or session, for everyone, or for the watchers of an identifier the tab
watches and whose check target its user may view when the event is sent.
"""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
from datalab_api.auth import sessions
from datalab_api.db import tables
from datalab_api.events import service as events
from datalab_common.events import Audience, Channel, Event
from sqlalchemy import select, update

from .conftest import ORIGIN, ApiSite
from .test_catalogue_objects import an_object, team

pytestmark = pytest.mark.anyio


def changed(object_id: uuid.UUID, *audiences: Audience) -> Event:
    return Event("object.changed", {"object_id": object_id, "change": "renamed"}, audiences)


@dataclass
class Place:
    workspace_id: uuid.UUID
    people: dict[str, uuid.UUID]
    report: uuid.UUID
    binned: uuid.UUID


async def place(site: ApiSite) -> Place:
    """ada's team, with a report shared with dan (outside the workspace) and a deleted one."""
    workspace_id, people = await team(site)
    report = await an_object(site, workspace_id, people["ada"])
    binned = await an_object(site, workspace_id, people["ada"], name="Old")
    async with site.database.transaction() as connection:
        await connection.execute(
            tables.permission.insert().values(
                id=uuid.uuid7(),
                workspace_id=workspace_id,
                target_id=report,
                target_type="object",
                principal_id=people["dan"],
                principal_type="user",
                level="view",
            )
        )
        await connection.execute(
            update(tables.object_)
            .where(tables.object_.c.id == binned)
            .values(deleted_at=site.clock.now())
        )
    return Place(workspace_id, people, report, binned)


def tab(user_id: uuid.UUID, *watched: uuid.UUID, session_id: uuid.UUID | None = None) -> events.Tab:
    return events.Tab(user_id, session_id or uuid.uuid7(), frozenset(watched))


@pytest.mark.req("T-NET-07")
async def test_an_event_for_users_sessions_or_everyone_reaches_only_them(api_site: ApiSite) -> None:
    found = await place(api_site)
    carol, dan = found.people["carol"], found.people["dan"]
    session = uuid.uuid7()
    other = uuid.uuid7()
    database = api_site.database.runtime()
    cases = [
        (Audience.of_users(carol), tab(carol), True),
        (Audience.of_users(carol), tab(dan), False),
        (Audience.of_sessions(session), tab(carol, session_id=session), True),
        # Another session of the same user: a sign-out elsewhere does not end this one.
        (Audience.of_sessions(session), tab(carol, session_id=other), False),
        (Audience.of_everyone(), tab(dan), True),
    ]
    for audience, receiver, expected in cases:
        event = Event("session.ended", {"reason": "signed_out"}, (audience,))
        assert await events.admits(database, receiver, event) is expected, (audience, receiver)


@pytest.mark.req("T-NET-07")
async def test_watchers_receive_only_what_their_user_may_view_when_it_is_sent(
    api_site: ApiSite,
) -> None:
    found = await place(api_site)
    people, report, binned, workspace_id = (
        found.people,
        found.report,
        found.binned,
        found.workspace_id,
    )
    database = api_site.database.runtime()
    on_report = Audience.watchers({workspace_id, report}, "object", report)
    on_workspace = Audience.watchers({workspace_id}, "workspace", workspace_id)
    on_binned = Audience.watchers({workspace_id, binned}, "object", binned)
    cases = [
        # A member who may view it, watching the workspace or the object.
        (on_report, tab(people["carol"], workspace_id), True),
        (on_report, tab(people["carol"], report), True),
        # Not watching any of its identifiers.
        (on_report, tab(people["carol"], uuid.uuid7()), False),
        # Shared with dan outside the workspace: the object, not the workspace (FR-WS-034).
        (on_report, tab(people["dan"], report), True),
        (on_workspace, tab(people["dan"], workspace_id), False),
        # Someone with no access, watching the identifiers anyway.
        (on_report, tab(uuid.uuid7(), workspace_id, report), False),
        # A deleted target is not viewable.
        (on_binned, tab(people["ada"], workspace_id, binned), False),
        (on_workspace, tab(people["carol"], workspace_id), True),
    ]
    for audience, receiver, expected in cases:
        assert await events.admits(database, receiver, changed(report, audience)) is expected, (
            audience,
            receiver,
        )


@pytest.mark.req("T-NET-07")
async def test_access_is_decided_when_the_event_is_sent(api_site: ApiSite) -> None:
    found = await place(api_site)
    carol = found.people["carol"]
    database = api_site.database.runtime()
    event = changed(found.report, Audience.watchers({found.report}, "object", found.report))
    receiver = tab(carol, found.report)
    assert await events.admits(database, receiver, event)
    async with api_site.database.transaction() as connection:
        await connection.execute(
            tables.workspace_member.delete().where(tables.workspace_member.c.principal_id == carol)
        )
    assert not await events.admits(database, receiver, event)
    async with api_site.database.transaction() as connection:
        await connection.execute(
            update(tables.user)
            .where(tables.user.c.id == found.people["dan"])
            .values(status="deactivated")
        )
    assert not await events.admits(database, tab(found.people["dan"], found.report), event)


def test_an_event_carries_exactly_the_fields_of_its_type() -> None:
    with pytest.raises(ValueError, match="exactly its fields"):
        Event("session.ended", {"reason": "x", "email": "a@example.org"}, (Audience.of_everyone(),))
    with pytest.raises(ValueError, match="exactly its fields"):
        Event("no.such", {}, (Audience.of_everyone(),))
    with pytest.raises(ValueError, match="an audience"):
        Audience(watched=frozenset({uuid.uuid7()}))


# The stream of one tab, driven directly with short intervals.

FAST = events.Timing(keep_alive=0.05, lifetime=5.0, retry=0.05, block_ms=20)


@dataclass
class Sent:
    id: str | None
    event: str | None
    data: Any
    comment: bool


def parse(chunk: str) -> Sent:
    fields: dict[str, str] = {}
    comment = False
    for line in chunk.strip("\n").split("\n"):
        if line.startswith(":"):
            comment = True
            continue
        name, _, value = line.partition(": ")
        fields[name] = value
    data = json.loads(fields["data"]) if "data" in fields else None
    return Sent(fields.get("id"), fields.get("event"), data, comment)


@dataclass
class Opened:
    site: ApiSite
    channel: Channel
    session_id: uuid.UUID
    user_id: uuid.UUID
    sent: list[Sent]
    task: asyncio.Task[None]

    async def until(self, count: int, *, kind: str | None = None) -> list[Sent]:
        """Wait for `count` events (comments not counted) of `kind`, or any kind."""
        async with asyncio.timeout(5):
            while len(self.events(kind)) < count:
                await asyncio.sleep(0.01)
        return self.events(kind)

    def events(self, kind: str | None = None) -> list[Sent]:
        return [
            item for item in self.sent if not item.comment and (kind is None or item.event == kind)
        ]

    async def closed(self) -> None:
        async with asyncio.timeout(5):
            await self.task


async def session_of(site: ApiSite, name: str) -> uuid.UUID:
    async with site.database.transaction() as connection:
        found = (
            (
                await connection.execute(
                    select(tables.session.c.id)
                    .where(tables.session.c.user_id == site.users[name])
                    .order_by(tables.session.c.created_at.desc(), tables.session.c.id.desc())
                )
            )
            .scalars()
            .first()
        )
    assert isinstance(found, uuid.UUID)
    return found


@pytest.fixture
async def opened(api_site: ApiSite) -> AsyncIterator[Any]:
    tasks: list[asyncio.Task[None]] = []

    async def open_one(name: str, *watched: uuid.UUID, last_event_id: str | None = None) -> Opened:
        async with await api_site.session(name):
            pass
        session_id = await session_of(api_site, name)
        state = api_site.transport.app.state  # type: ignore[attr-defined]
        channel: Channel = state.events
        sent: list[Sent] = []
        receiver = events.Tab(api_site.users[name], session_id, frozenset(watched))

        async def run() -> None:
            async for chunk in events.stream(
                channel,
                api_site.database.runtime(),
                receiver,
                last_event_id=last_event_id,
                timing=FAST,
                ended=lambda: events.session_ended(state.authentication, session_id),
            ):
                sent.append(parse(chunk))

        task = asyncio.create_task(run())
        tasks.append(task)
        # The stream has read its starting position once its first keep-alive is out.
        async with asyncio.timeout(5):
            while not sent:
                await asyncio.sleep(0.01)
        return Opened(api_site, channel, session_id, api_site.users[name], sent, task)

    yield open_one
    for task in tasks:
        task.cancel()


@pytest.mark.req("T-NET-07")
async def test_a_tab_receives_its_events_in_order_and_nothing_else(
    api_site: ApiSite, opened: Any
) -> None:
    found = await place(api_site)
    carol = await opened("carol", found.workspace_id)
    watchers = Audience.watchers({found.workspace_id}, "object", found.report)
    await carol.channel.publish(changed(found.report, watchers))
    await carol.channel.publish(changed(found.report, Audience.of_users(found.people["dan"])))
    binned = Audience.watchers({found.workspace_id}, "object", found.binned)
    await carol.channel.publish(changed(found.binned, binned))
    await carol.channel.publish(
        Event(
            "system",
            {"kind": "maintenance", "at": "2026-12-01T00:00:00+00:00"},
            (Audience.of_everyone(),),
        )
    )
    received = await carol.until(2)
    assert [(item.event, item.data) for item in received] == [
        ("object.changed", {"object_id": str(found.report), "change": "renamed"}),
        ("system", {"kind": "maintenance", "at": "2026-12-01T00:00:00+00:00"}),
    ]
    assert all(item.id is not None for item in received)
    await asyncio.sleep(0.1)
    assert len(carol.events()) == 2


async def test_a_tab_resumes_after_its_last_event_once_each(api_site: ApiSite, opened: Any) -> None:
    await api_site.person("ada")
    first = await opened("ada")
    ada = Audience.of_users(api_site.users["ada"])
    for reason in ("one", "two", "three"):
        await first.channel.publish(
            Event("session.ended", {"reason": reason}, (Audience.of_sessions(uuid.uuid7()),))
        )
        await first.channel.publish(Event("permission.changed", {"object_id": reason}, (ada,)))
    received = await first.until(3)
    first.task.cancel()
    api_site.clock.advance(4 * 60)
    again = await opened("ada", last_event_id=received[0].id)
    resumed = await again.until(2)
    assert [item.data["object_id"] for item in resumed] == ["two", "three"]
    assert [item.id for item in resumed] == [item.id for item in received[1:]]


async def test_an_expired_malformed_or_lost_position_starts_with_resync(
    api_site: ApiSite, opened: Any
) -> None:
    await api_site.person("ada")
    first = await opened("ada")
    ada = (Audience.of_users(api_site.users["ada"]),)
    await first.channel.publish(Event("permission.changed", {"object_id": "x"}, ada))
    await first.channel.publish(Event("permission.changed", {"object_id": "y"}, ada))
    received, _second = await first.until(2)
    assert received.id is not None
    api_site.clock.advance(5 * 60 + 1)
    for position in (received.id, "not-an-id", "9" * 40):
        again = await opened("ada", last_event_id=position)
        (resync,) = await again.until(1)
        assert (resync.event, resync.data["kind"]) == ("system", "resync")
    api_site.valkey.restart()
    lost = await opened("ada", last_event_id=f"{int(api_site.clock.now().timestamp() * 1000)}-0")
    assert (await lost.until(1))[0].data["kind"] == "resync"


async def test_events_lost_with_valkey_give_resync_even_when_newer_ones_exist(
    api_site: ApiSite, opened: Any
) -> None:
    await api_site.person("ada")
    first = await opened("ada")
    ada = (Audience.of_users(api_site.users["ada"]),)
    await first.channel.publish(Event("permission.changed", {"object_id": "one"}, ada))
    (one,) = await first.until(1)
    first.task.cancel()
    await first.channel.publish(Event("permission.changed", {"object_id": "two"}, ada))
    api_site.valkey.restart()
    await first.channel.publish(Event("permission.changed", {"object_id": "three"}, ada))
    again = await opened("ada", last_event_id=one.id)
    (resync,) = await again.until(1)
    # The interface reloads what it shows: "three" is read with it, not sent again.
    assert resync.data["kind"] == "resync"


async def test_an_unreadable_entry_is_passed_over(api_site: ApiSite, opened: Any) -> None:
    from datalab_common.events import STREAM

    await api_site.person("ada")
    ada = await opened("ada")
    # Written by a newer version, say, with a type this one does not know.
    unreadable = await api_site.valkey.xadd(
        STREAM, {"type": "later.kind", "data": "{}", "audiences": "[]"}
    )
    # With nothing after it, the position still moves past it: the keep-alive carries its id,
    # instead of the entry being read again and again.
    async with asyncio.timeout(5):
        while not any(item.comment and item.id == unreadable.decode() for item in ada.sent):
            await asyncio.sleep(0.01)
    await ada.channel.publish(
        Event("permission.changed", {"object_id": "x"}, (Audience.of_users(ada.user_id),))
    )
    (received,) = await ada.until(1)
    assert received.data == {"object_id": "x"}


async def test_a_quiet_tab_resumes_from_the_position_its_keep_alives_carry(
    api_site: ApiSite, opened: Any
) -> None:
    await api_site.person("ada")
    await api_site.person("bob")
    ada = await opened("ada")
    for _ in range(2):
        await ada.channel.publish(
            Event(
                "permission.changed",
                {"object_id": "x"},
                (Audience.of_users(api_site.users["bob"]),),
            )
        )
    newest = await ada.channel.newest()
    async with asyncio.timeout(5):
        while not any(item.comment and item.id == newest for item in ada.sent):
            await asyncio.sleep(0.01)
    ada.task.cancel()
    # Long after, with nothing published since: nothing was missed, so no resync.
    api_site.clock.advance(20 * 60)
    again = await opened("ada", last_event_id=newest)
    await asyncio.sleep(0.2)
    assert again.events() == []
    # What is published while it reconnects is not lost.
    await again.channel.publish(
        Event("permission.changed", {"object_id": "y"}, (Audience.of_users(api_site.users["ada"]),))
    )
    assert (await again.until(1))[0].data == {"object_id": "y"}


async def test_a_cancelled_stream_no_longer_counts_among_the_open_ones(api_site: ApiSite) -> None:
    import anyio

    await api_site.person("ada")
    async with await api_site.session("ada"):
        pass
    session_id = await session_of(api_site, "ada")
    state = api_site.transport.app.state  # type: ignore[attr-defined]
    receiver = events.Tab(api_site.users["ada"], session_id, frozenset())
    key = f"datalab:events:open:{receiver.user_id}"
    assert await state.events.open_stream(receiver.user_id, receiver.key)
    started = anyio.Event()

    async def consume() -> None:
        async for _chunk in events.stream(
            state.events,
            api_site.database.runtime(),
            receiver,
            last_event_id=None,
            timing=FAST,
            ended=lambda: events.session_ended(state.authentication, session_id),
        ):
            started.set()

    # As Starlette cancels the response's task group when the client goes away.
    async with anyio.create_task_group() as group:
        group.start_soon(consume)
        await started.wait()
        group.cancel_scope.cancel()
    async with asyncio.timeout(5):
        while api_site.valkey.sets.get(key):
            await asyncio.sleep(0.01)


async def test_a_signed_out_or_revoked_session_receives_session_ended_and_closes(
    api_site: ApiSite, opened: Any
) -> None:
    await api_site.person("ada")
    # Signed out: the event published by the sign-out reaches the tab at once.
    tab_one = await opened("ada")
    await tab_one.channel.publish(
        Event(
            "session.ended", {"reason": "signed_out"}, (Audience.of_sessions(tab_one.session_id),)
        )
    )
    await tab_one.closed()
    assert [item.data for item in tab_one.events()] == [{"reason": "signed_out"}]
    # Revoked without any event (Valkey lost it): seen at the next keep-alive.
    tab_two = await opened("ada")
    async with api_site.database.transaction() as connection:
        await sessions.revoke(connection, tab_two.session_id, now=api_site.clock.now())
    await tab_two.closed()
    assert [item.data for item in tab_two.events()] == [{"reason": "revoked"}]
    # Idle past its lifetime.
    tab_three = await opened("ada")
    api_site.clock.advance(9 * 3600)
    await tab_three.closed()
    assert [item.data for item in tab_three.events()] == [{"reason": "expired"}]


async def test_a_stream_survives_valkey_and_resyncs_when_it_returns(
    api_site: ApiSite, opened: Any
) -> None:
    await api_site.person("ada")
    api_site.valkey.answering = False
    ada = await opened("ada")
    await ada.channel.publish(
        Event("permission.changed", {"object_id": "lost"}, (Audience.of_users(ada.user_id),))
    )
    await asyncio.sleep(0.2)
    assert ada.events() == []
    assert any(item.comment for item in ada.sent)
    api_site.valkey.answering = True
    (resync,) = await ada.until(1)
    assert resync.data["kind"] == "resync"
    await ada.channel.publish(
        Event("permission.changed", {"object_id": "new"}, (Audience.of_users(ada.user_id),))
    )
    assert (await ada.until(1, kind="permission.changed"))[0].data == {"object_id": "new"}


async def test_a_stream_ends_after_its_lifetime(api_site: ApiSite) -> None:
    await api_site.person("ada")
    async with await api_site.session("ada"):
        pass
    session_id = await session_of(api_site, "ada")
    state = api_site.transport.app.state  # type: ignore[attr-defined]
    chunks = [
        chunk
        async for chunk in events.stream(
            state.events,
            api_site.database.runtime(),
            events.Tab(api_site.users["ada"], session_id, frozenset()),
            last_event_id=None,
            timing=events.Timing(keep_alive=0.05, lifetime=0.2, retry=0.05, block_ms=20),
            ended=lambda: events.session_ended(state.authentication, session_id),
        )
    ]
    assert chunks and all(parse(chunk).comment for chunk in chunks)


# The endpoint: refusals, limits, and the events published by ending sessions.


async def test_the_endpoint_needs_a_session_and_no_token(api_site: ApiSite) -> None:
    await api_site.person("ada")
    async with httpx.AsyncClient(transport=api_site.transport, base_url=ORIGIN) as anonymous:
        assert (await anonymous.get("/api/v1/events")).status_code == 401
    async with await api_site.token("ada", ["read"]) as script:
        refused = await script.get("/api/v1/events")
    assert (refused.status_code, refused.json()["code"]) == (403, "permission_denied")


async def test_the_endpoint_streams_and_limits_watched_identifiers(api_site: ApiSite) -> None:
    await api_site.person("ada")
    async with await api_site.session("ada") as ada:
        many: list[tuple[str, str | int | float | bool | None]] = [
            ("object_id", str(uuid.uuid7())) for _ in range(51)
        ]
        assert (await ada.get("/api/v1/events", params=many)).status_code == 400
        # Fifty-one across two lists: the total is bounded too.
        spread = [("workspace_id", str(uuid.uuid7())) for _ in range(26)] + many[:25]
        assert (await ada.get("/api/v1/events", params=spread)).status_code == 400
        answer = await ada.get("/api/v1/events", params=many[:50])
    assert answer.status_code == 200
    assert answer.headers["content-type"].startswith("text/event-stream")
    assert answer.headers["cache-control"] == "no-store"
    assert answer.text.startswith(":")


async def test_a_sixth_open_stream_is_refused(api_site: ApiSite) -> None:
    await api_site.person("ada")
    key = f"datalab:events:open:{api_site.users['ada']}"
    now = api_site.clock.now().timestamp() * 1000
    api_site.valkey.sets[key] = {f"tab-{index}": now for index in range(5)}
    async with await api_site.session("ada") as ada:
        refused = await ada.get("/api/v1/events")
        assert (refused.status_code, refused.json()["code"]) == (429, "too_many_streams")
        # A stream not kept alive for a minute no longer counts.
        api_site.clock.advance(61)
        assert (await ada.get("/api/v1/events")).status_code == 200
    assert len(api_site.valkey.sets[key]) == 0
    # Without Valkey the limit is relaxed.
    api_site.valkey.answering = False
    api_site.valkey.sets[key] = {f"tab-{index}": now for index in range(5)}
    async with await api_site.session("ada") as ada:
        assert (await ada.get("/api/v1/events")).status_code == 200


def published(site: ApiSite) -> list[Event]:
    from datalab_common.events import STREAM, decode

    return [
        event for _id, fields in site.valkey.streams.get(STREAM, []) if (event := decode(fields))
    ]


async def test_ending_a_session_publishes_session_ended_to_its_tabs(api_site: ApiSite) -> None:
    await api_site.person("ada")
    await api_site.person("root", platform_admin=True)
    async with await api_site.session("ada") as ada:
        session_id = await session_of(api_site, "ada")
        assert (await ada.post("/api/v1/auth/logout")).status_code == 200
    async with await api_site.session("ada") as ada:
        async with await api_site.session("ada"):
            second_id = await session_of(api_site, "ada")
        assert (await ada.delete(f"/api/v1/me/sessions/{second_id}")).status_code == 204
    async with await api_site.session("root") as root:
        answer = await root.post(f"/api/v1/users/{api_site.users['ada']}/deactivate")
        assert answer.status_code == 200
    assert [(event.data, event.audiences) for event in published(api_site)] == [
        ({"reason": "signed_out"}, (Audience.of_sessions(session_id),)),
        ({"reason": "revoked"}, (Audience.of_sessions(second_id),)),
        ({"reason": "deactivated"}, (Audience.of_users(api_site.users["ada"]),)),
    ]


async def test_a_sign_out_succeeds_without_valkey(api_site: ApiSite) -> None:
    await api_site.person("ada")
    api_site.valkey.answering = False
    async with await api_site.session("ada") as ada:
        assert (await ada.post("/api/v1/auth/logout")).status_code == 200
    assert published(api_site) == []
