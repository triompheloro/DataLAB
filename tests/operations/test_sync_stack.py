# SPDX-License-Identifier: AGPL-3.0-or-later
"""The sync service in the installed stack, through the gateway (WP-M1-38, acceptance criteria 1
to 4; FR-COLLAB-002, NFR-REL-001, T-API-08, T-API-15).

The clients are small WebSocket clients written here (the repository has no WebSocket client
library, and a new dependency is not needed for this): they speak realtime.md's protocol over
TLS to `https://localhost`, as a browser does, with documents of the test-only `scratch` kind
(the stack tests' images are built with it, #158 decision 20). The people, their sessions and the
documents are made inside the API container, as the API's own database role does; everything
after that goes through the gateway.
"""

import asyncio
import base64
import contextlib
import hashlib
import json
import os
import ssl
import statistics
import struct
import time
from dataclasses import dataclass, field
from typing import Any, Final

import httpx
import pytest
from datalab_common.testing_stack import HOSTNAME, Stack

ORIGIN: Final = f"https://{HOSTNAME}"
CLIENTS: Final = 10
P95_LIMIT_SECONDS: Final = 1.0
REVOCATION_LIMIT_SECONDS: Final = 5.0
GUID: Final = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

# Run in the API container: people with sessions, in a workspace of their own, and three documents
# of the scratch kind made by client 7, whose record `settings` is the item (7, 3).
PROVISION: Final = r"""
import asyncio
import json
import uuid

import datalab_core
from datetime import timedelta

from datalab_api.auth import sessions
from datalab_api.authz import service as authz
from datalab_api.db import tables
from datalab_api.settings import ApiSettings
from datalab_common import config, tls
from datalab_common.clock import SystemClock
from datalab_common.database import CREDENTIAL_FILE, Database, DatabaseSettings
from sqlalchemy import insert

LIFETIMES = sessions.Lifetimes(idle=timedelta(hours=1), maximum=timedelta(hours=2))


async def main() -> None:
    settings = config.load(ApiSettings)
    password = config.read_secret(settings.secrets_path, CREDENTIAL_FILE)
    database = Database.connect(
        config.load(DatabaseSettings), password, tls=tls.client_context(settings.secrets_path)
    )
    now = SystemClock().now()
    out: dict[str, dict[str, str]] = {}
    people: dict[str, uuid.UUID] = {}
    async with database.transaction() as connection:
        workspace_id = uuid.uuid7()
        await connection.execute(
            insert(tables.workspace).values(id=workspace_id, name="Sync stack")
        )
        for name, role in (("ada", "administrator"), ("bob", "editor"), ("carol", "viewer")):
            user_id = uuid.uuid7()
            suffix = uuid.uuid4().hex[:8]
            await connection.execute(
                insert(tables.user).values(
                    id=user_id,
                    email=f"{name}-{suffix}@example.org",
                    display_name=name,
                    subject=f"{name}-{suffix}",
                    origin="federated",
                    is_platform_admin=False,
                )
            )
            await authz.create_personal_workspace(connection, user_id, f"{name} {suffix}")
            await connection.execute(
                insert(tables.workspace_member).values(
                    workspace_id=workspace_id,
                    principal_id=user_id,
                    principal_type="user",
                    role=role,
                )
            )
            opened = await sessions.open_session(
                connection,
                user_id=user_id,
                method="federated",
                two_factor=False,
                idp_session_id=None,
                address=None,
                user_agent=None,
                now=now,
                lifetimes=LIFETIMES,
            )
            people[name] = user_id
            out[name] = {
                "id": str(user_id),
                "cookie": opened.token,
                "csrf": sessions.csrf_token(opened.token),
            }
        await authz.scope_system(connection)
        documents = []
        for name in ("latency", "durability", "revocation"):
            document_id = uuid.uuid7()
            await connection.execute(
                insert(tables.object_).values(
                    id=document_id,
                    workspace_id=workspace_id,
                    folder_id=None,
                    type="sheet",
                    name=name,
                    owner_id=people["ada"],
                )
            )
            await connection.execute(
                insert(tables.document).values(
                    id=document_id,
                    workspace_id=workspace_id,
                    kind="scratch",
                    schema_version=2,
                    snapshot=datalab_core.create("scratch", 7),
                )
            )
            documents.append(str(document_id))
    await database.close()
    print(json.dumps({"workspace": str(workspace_id), "people": out, "documents": documents}))


asyncio.run(main())
"""


def varuint(value: int) -> bytes:
    out = bytearray()
    while value > 0x7F:
        out.append(0x80 | (value & 0x7F))
        value >>= 7
    out.append(value)
    return bytes(out)


def read_varuint(data: bytes, at: int) -> tuple[int, int]:
    value = shift = 0
    while True:
        byte = data[at]
        at += 1
        value |= (byte & 0x7F) << shift
        if byte < 0x80:
            return value, at
        shift += 7


def update_of(client: int, clock: int, value: float) -> bytes:
    """A Yjs update: one item from `client` at `clock` that sets `settings.seed` of the scratch
    document to `value` (the settings record is the item (7, 3) of the document's first state)."""
    return (
        bytes([1, 1])
        + varuint(client)
        + varuint(clock)
        + bytes([0x28, 0, 7, 3, 4])
        + b"seed"
        + bytes([1, 0x7C])
        + struct.pack(">f", value)
        + bytes([0])
    )


def sync_frame(step: int, payload: bytes) -> bytes:
    """A binary frame of the document channel: channel 0, kind 0 (sync), the step, the payload."""
    return bytes([0, 0, step]) + varuint(len(payload)) + payload


def state_vector_of(payload: bytes) -> dict[int, int]:
    count, at = read_varuint(payload, 0)
    found: dict[int, int] = {}
    for _ in range(count):
        client, at = read_varuint(payload, at)
        found[client], at = read_varuint(payload, at)
    return found


@dataclass
class Message:
    kind: str  # text, binary or close
    data: bytes = b""
    code: int = 0

    def json(self) -> dict[str, Any]:
        found: dict[str, Any] = json.loads(self.data)
        return found


class Socket:
    """Enough of RFC 6455 for the sync protocol: one connection, whole frames."""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.reader, self.writer = reader, writer

    @classmethod
    async def open(cls, stack: Stack, document: str, origin: str | None = ORIGIN) -> Socket:
        context = ssl.create_default_context(cafile=str(stack.authority))
        reader, writer = await asyncio.open_connection(HOSTNAME, 443, ssl=context)
        key = base64.b64encode(os.urandom(16)).decode()
        lines = [
            f"GET /sync/v1/{document} HTTP/1.1",
            f"Host: {HOSTNAME}",
            "Upgrade: websocket",
            "Connection: Upgrade",
            f"Sec-WebSocket-Key: {key}",
            "Sec-WebSocket-Version: 13",
        ]
        if origin is not None:
            lines.append(f"Origin: {origin}")
        writer.write(("\r\n".join(lines) + "\r\n\r\n").encode())
        head = await reader.readuntil(b"\r\n\r\n")
        status = head.split(b"\r\n", 1)[0]
        if b" 101 " not in status:
            writer.close()
            raise ConnectionRefusedError(status.decode())
        accepted = base64.b64encode(hashlib.sha1(key.encode() + GUID).digest())  # noqa: S324 - RFC 6455
        assert accepted in head
        return cls(reader, writer)

    def send(self, opcode: int, payload: bytes) -> None:
        mask = os.urandom(4)
        size = len(payload)
        head = bytes([0x80 | opcode])
        if size < 126:
            head += bytes([0x80 | size])
        elif size < 65536:
            head += bytes([0x80 | 126]) + struct.pack(">H", size)
        else:
            head += bytes([0x80 | 127]) + struct.pack(">Q", size)
        masked = bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))
        self.writer.write(head + mask + masked)

    def send_json(self, value: dict[str, Any]) -> None:
        self.send(1, json.dumps(value).encode())

    def send_binary(self, payload: bytes) -> None:
        self.send(2, payload)

    async def receive(self) -> Message:
        """The next text, binary or close message; pings are answered here."""
        while True:
            head = await self.reader.readexactly(2)
            opcode, size = head[0] & 0x0F, head[1] & 0x7F
            if size == 126:
                (size,) = struct.unpack(">H", await self.reader.readexactly(2))
            elif size == 127:
                (size,) = struct.unpack(">Q", await self.reader.readexactly(8))
            payload = await self.reader.readexactly(size)
            if opcode == 1:
                return Message("text", payload)
            if opcode == 2:
                return Message("binary", payload)
            if opcode == 8:
                code = struct.unpack(">H", payload[:2])[0] if len(payload) >= 2 else 1005
                return Message("close", payload[2:], code)
            if opcode == 9:
                self.send(10, payload)

    async def close(self) -> None:
        self.writer.close()
        with contextlib.suppress(OSError, ssl.SSLError):
            await self.writer.wait_closed()


@dataclass
class People:
    workspace: str
    cookies: dict[str, tuple[str, str, str]]  # name -> (user id, session cookie, csrf token)
    documents: list[str]


@pytest.fixture(scope="module")
def people(stack: Stack) -> People:
    found = stack.compose("exec", "-T", "api", "python", "-c", PROVISION)
    made = json.loads(found.stdout.strip().splitlines()[-1])
    return People(
        made["workspace"],
        {name: (who["id"], who["cookie"], who["csrf"]) for name, who in made["people"].items()},
        made["documents"],
    )


def api(stack: Stack, people: People, name: str) -> httpx.Client:
    """A browser of `name`, signed in, talking to the API through the gateway."""
    _, cookie, csrf = people.cookies[name]
    return httpx.Client(
        base_url=ORIGIN,
        verify=ssl.create_default_context(cafile=str(stack.authority)),
        headers={"Cookie": f"__Host-dl_session={cookie}", "Origin": ORIGIN, "X-DL-CSRF": csrf},
        timeout=15,
    )


def token(stack: Stack, people: People, name: str, document: str, access: str = "write") -> str:
    with api(stack, people, name) as client:
        answer = client.post(f"/api/v1/documents/{document}/token", json={"access": access})
    assert answer.status_code in (200, 201), answer.text
    found: str = answer.json()["token"]
    return found


@dataclass
class Editor:
    """A client of one document: it writes updates of its own and records what it hears."""

    socket: Socket
    client: int
    sent: dict[int, float] = field(default_factory=dict)  # clock -> time sent
    acknowledged: int = 0  # updates acknowledged, which are the clocks 0 .. n-1
    heard: dict[tuple[int, int], float] = field(default_factory=dict)  # (client, clock) -> time
    vector: dict[int, int] = field(default_factory=dict)  # the service's state vector
    revoked: bool = False
    closed: int | None = None
    closed_at: float = 0.0
    task: asyncio.Task[None] | None = None

    @classmethod
    async def join(cls, stack: Stack, document: str, signed: str, client: int) -> Editor:
        socket = await Socket.open(stack, document)
        socket.send_json({"type": "auth", "token": signed})
        ready = await socket.receive()
        assert ready.kind == "text", ready
        assert ready.json()["type"] == "ready", ready.json()
        socket.send_binary(sync_frame(0, b"\x00"))
        editor = cls(socket, client)
        # The service's step 1 carries its state vector; its step 2 follows.
        while not editor.vector:
            message = await socket.receive()
            assert message.kind == "binary", message
            editor.hear(message)
        editor.task = asyncio.create_task(editor.listen())
        return editor

    def hear(self, message: Message) -> None:
        data = message.data
        assert data[:2] == bytes([0, 0]), data[:8]
        step, at = read_varuint(data, 2)
        size, at = read_varuint(data, at)
        payload = data[at : at + size]
        if step == 0:
            self.vector = state_vector_of(payload)
        elif step == 2 and payload[:2] == bytes([1, 1]):
            client, at = read_varuint(payload, 2)
            clock, _ = read_varuint(payload, at)
            self.heard[(client, clock)] = time.monotonic()

    async def listen(self) -> None:
        try:
            while True:
                message = await self.socket.receive()
                if message.kind == "close":
                    self.closed, self.closed_at = message.code, time.monotonic()
                    return
                if message.kind == "binary":
                    self.hear(message)
                elif message.json()["type"] == "ack":
                    self.acknowledged += 1
                elif message.json()["type"] == "revoked":
                    self.revoked = True
        except asyncio.IncompleteReadError, ConnectionError, ssl.SSLError:
            self.closed, self.closed_at = -1, time.monotonic()

    def write(self, clock: int) -> None:
        self.sent[clock] = time.monotonic()
        self.socket.send_binary(sync_frame(2, update_of(self.client, clock, clock / 100)))

    async def leave(self) -> None:
        if self.task is not None:
            self.task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.task
        await self.socket.close()


def percentile(samples: list[float], share: float) -> float:
    return statistics.quantiles(samples, n=100, method="inclusive")[int(share * 100) - 1]


@pytest.mark.req("NFR-OPS-001")
def test_the_sync_service_is_part_of_the_installation_and_reported_healthy(stack: Stack) -> None:
    states = {entry["Service"]: entry for entry in stack.containers()}
    assert states["sync"]["Health"] == "healthy"
    status = stack.tool("status")
    assert status.returncode == 0
    assert any(line.startswith("sync") and "healthy" in line for line in status.stdout.splitlines())
    assert "sync" in {name for name, entry in states.items() if entry["State"] == "running"}


@pytest.mark.req("FR-COLLAB-002")
def test_ten_clients_through_the_gateway_hear_each_change_within_a_second_at_the_95th_percentile(
    stack: Stack, people: People
) -> None:
    document = people.documents[0]
    tokens = [
        token(stack, people, "ada" if index % 2 == 0 else "bob", document)
        for index in range(CLIENTS)
    ]
    updates = 15

    async def scenario() -> list[float]:
        editors = [
            await Editor.join(stack, document, signed, 1000 + index)
            for index, signed in enumerate(tokens)
        ]
        # Each client writes every 100 ms, from its own offset, as people typing would.
        for clock in range(updates):
            for editor in editors:
                editor.write(clock)
                await asyncio.sleep(0.01)
            await asyncio.sleep(0.05)
        await asyncio.sleep(2)
        samples = []
        for editor in editors:
            assert editor.closed is None
            for other in editors:
                if other is editor:
                    continue
                for clock, sent in other.sent.items():
                    heard = editor.heard.get((other.client, clock))
                    assert heard is not None, (editor.client, other.client, clock)
                    samples.append(heard - sent)
        assert all(editor.acknowledged == updates for editor in editors)
        for editor in editors:
            await editor.leave()
        return samples

    samples = asyncio.run(scenario())
    p95 = percentile(samples, 0.95)
    print(f"sync latency through the gateway: p95 {p95 * 1000:.1f} ms over {len(samples)} receipts")
    assert len(samples) == CLIENTS * (CLIENTS - 1) * updates
    assert p95 < P95_LIMIT_SECONDS


@pytest.mark.req("NFR-REL-001")
def test_killing_the_sync_container_while_clients_write_loses_no_acknowledged_update(
    stack: Stack, people: People
) -> None:
    document = people.documents[1]
    tokens = [token(stack, people, "ada", document), token(stack, people, "bob", document)]

    async def writers() -> list[Editor]:
        editors = [
            await Editor.join(stack, document, signed, 2000 + index)
            for index, signed in enumerate(tokens)
        ]
        clock = 0
        killed = False
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            if all(editor.closed is not None for editor in editors):
                break
            for editor in editors:
                if editor.closed is None:
                    with contextlib.suppress(ConnectionError):
                        editor.write(clock)
            clock += 1
            await asyncio.sleep(0.02)
            if not killed and min(editor.acknowledged for editor in editors) >= 20:
                killed = True
                # The container is killed (SIGKILL) while the clients keep writing.
                await asyncio.to_thread(stack.compose, "kill", "sync")
        assert killed
        for editor in editors:
            await editor.leave()
        return editors

    editors = asyncio.run(writers())
    assert all(editor.acknowledged >= 20 for editor in editors)
    stack.compose("up", "--detach", "--wait", "sync")

    async def reread() -> dict[int, int]:
        reader = await Editor.join(
            stack, document, token(stack, people, "ada", document, "read"), 3000
        )
        vector = dict(reader.vector)
        await reader.leave()
        return vector

    vector = asyncio.run(reread())
    for editor in editors:
        # Every acknowledged update, the clocks 0 .. n-1 of the client, is in what is served.
        assert vector.get(editor.client, 0) >= editor.acknowledged, (editor.client, vector)


@pytest.mark.req("FR-WS-030")
@pytest.mark.req("T-API-08")
@pytest.mark.req("NFR-OPS-004")
def test_a_permission_removed_through_the_api_closes_the_connection_with_4403_within_5_seconds(
    stack: Stack, people: People
) -> None:
    document = people.documents[2]
    carol, ada = people.cookies["carol"][0], "ada"
    path = f"/api/v1/objects/{document}/permissions"
    with api(stack, people, ada) as manager:
        given = manager.put(
            path,
            json={"items": [{"principal_id": carol, "principal_type": "user", "level": "edit"}]},
        )
        assert given.status_code == 200, given.text
        signed = token(stack, people, "carol", document)

        async def scenario() -> tuple[Editor, float]:
            editor = await Editor.join(stack, document, signed, 4000)
            editor.write(0)
            await asyncio.sleep(0.5)
            assert editor.acknowledged == 1
            assert editor.closed is None
            started = time.monotonic()
            removed = await asyncio.to_thread(manager.put, path, json={"items": []})
            assert removed.status_code == 200, removed.text
            while editor.closed is None and time.monotonic() - started < 15:
                await asyncio.sleep(0.05)
            await editor.leave()
            return editor, started

        editor, started = asyncio.run(scenario())
    assert editor.revoked
    assert editor.closed == 4403
    # The service's logs name no token (NFR-OPS-004).
    assert signed not in stack.compose("logs", "--no-color", "sync").stdout
    assert editor.closed_at - started < REVOCATION_LIMIT_SECONDS
    print(f"revocation: closed 4403 after {editor.closed_at - started:.2f} s")
    # The control: a write token is no longer issued to her.
    with api(stack, people, "carol") as client:
        again = client.post(f"/api/v1/documents/{document}/token", json={"access": "write"})
    assert again.status_code == 403
