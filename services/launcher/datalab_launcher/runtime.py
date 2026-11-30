# SPDX-License-Identifier: AGPL-3.0-or-later
"""The container runtime, reached through its socket (repository.md, backend rule 5).

Only this module speaks to the engine, and only for the operations the launcher needs. An
engine's own error message is never passed on: it can name paths and images of the host.
"""

# datalab: internal-network — the container engine's unix socket on this host
import http.client
import json
import socket
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import quote

TIMEOUT_SECONDS = 30
# The most of a container's output that is read: a task's result is one short line.
LOG_BYTES = 65536


class RuntimeFailureError(Exception):
    """The engine could not be reached or refused an operation."""


@dataclass(frozen=True)
class Container:
    name: str
    status: str
    oom_killed: bool
    labels: dict[str, str]
    exit_code: int | None = None
    # The container's address on its own network: where its calls come from.
    address: str | None = None


@dataclass(frozen=True)
class Network:
    name: str
    labels: dict[str, str]


class Runtime(Protocol):
    def create(self, name: str, spec: dict[str, Any]) -> None: ...
    def start(self, name: str) -> None: ...
    def get(self, name: str) -> Container | None: ...
    def containers(self, labels: Sequence[str]) -> list[Container]:
        """The containers carrying every one of `labels`, each `key` or `key=value`."""
        ...

    def logs(self, name: str) -> str:
        """What the container wrote to its standard output, the end of it, bounded."""
        ...

    def usage(self, name: str) -> tuple[float, int]:
        """CPU seconds and the highest memory use (bytes) the engine reports."""
        ...

    def remove(self, name: str) -> None: ...
    def create_network(self, name: str, labels: dict[str, str]) -> None:
        """An internal network: no route out of it, and none to the other networks."""
        ...

    def networks(self, labels: Sequence[str]) -> list[Network]: ...
    def connect(self, network: str, container: str, alias: str) -> None: ...
    def disconnect(self, network: str, container: str) -> None: ...
    def remove_network(self, name: str) -> None: ...


class _Connection(http.client.HTTPConnection):
    def __init__(self, path: Path) -> None:
        super().__init__("localhost", timeout=TIMEOUT_SECONDS)
        self._path = path

    def connect(self) -> None:
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(TIMEOUT_SECONDS)
        self.sock.connect(str(self._path))


class Docker:
    def __init__(self, socket_path: Path) -> None:
        self._socket = socket_path

    def _answer(
        self, method: str, path: str, body: object, missing: bool
    ) -> tuple[bytes | None, str]:
        """The answer's bytes and content type; None when the thing is not there and `missing`
        allows it."""
        connection = _Connection(self._socket)
        try:
            data = None if body is None else json.dumps(body)
            connection.request(method, path, data, {"Content-Type": "application/json"})
            answer = connection.getresponse()
            payload = answer.read()
        except OSError, http.client.HTTPException:
            raise RuntimeFailureError("the container engine cannot be reached") from None
        finally:
            connection.close()
        if answer.status == 404 and missing:
            return None, ""
        if answer.status >= 300:
            raise RuntimeFailureError(f"the container engine answered {answer.status}")
        return payload, answer.getheader("Content-Type") or ""

    def _raw(self, method: str, path: str) -> bytes:
        payload, _ = self._answer(method, path, None, False)
        return payload or b""

    def _call(self, method: str, path: str, body: object = None, *, missing: bool = False) -> Any:
        """The decoded answer; None when the thing is not there and `missing` allows it."""
        payload, _ = self._answer(method, path, body, missing)
        return json.loads(payload) if payload else None

    def create(self, name: str, spec: dict[str, Any]) -> None:
        self._call("POST", f"/containers/create?name={quote(name)}", spec)

    def start(self, name: str) -> None:
        self._call("POST", f"/containers/{quote(name)}/start")

    def get(self, name: str) -> Container | None:
        found = self._call("GET", f"/containers/{quote(name)}/json", missing=True)
        if found is None:
            return None
        state = found["State"]
        exit_code = state.get("ExitCode") if state["Status"] == "exited" else None
        return Container(
            name,
            state["Status"],
            bool(state.get("OOMKilled")),
            found["Config"].get("Labels") or {},
            exit_code,
            next(
                (
                    net["IPAddress"]
                    for net in (found.get("NetworkSettings") or {}).get("Networks", {}).values()
                    if net.get("IPAddress")
                ),
                None,
            ),
        )

    def containers(self, labels: Sequence[str]) -> list[Container]:
        filters = quote(json.dumps({"label": list(labels)}))
        listed = self._call("GET", f"/containers/json?all=true&filters={filters}")
        return [
            Container(item["Names"][0].lstrip("/"), item["State"], False, item.get("Labels") or {})
            for item in listed
        ]

    def logs(self, name: str) -> str:
        raw = self._raw("GET", f"/containers/{quote(name)}/logs?stdout=1&stderr=0&tail=20")
        # The engine frames each chunk: one byte for the stream, three zeros, four of length.
        text = bytearray()
        position = 0
        while position + 8 <= len(raw) and len(text) < LOG_BYTES:
            size = int.from_bytes(raw[position + 4 : position + 8], "big")
            text += raw[position + 8 : position + 8 + size]
            position += 8 + size
        return text[:LOG_BYTES].decode("utf-8", errors="replace")

    def usage(self, name: str) -> tuple[float, int]:
        stats = self._call("GET", f"/containers/{quote(name)}/stats?stream=false&one-shot=true")
        memory = stats.get("memory_stats", {})
        cpu = stats.get("cpu_stats", {}).get("cpu_usage", {}).get("total_usage", 0)
        return cpu / 1e9, max(memory.get("max_usage", 0), memory.get("usage", 0))

    def remove(self, name: str) -> None:
        self._call("DELETE", f"/containers/{quote(name)}?force=true&v=true", missing=True)

    def create_network(self, name: str, labels: dict[str, str]) -> None:
        self._call(
            "POST",
            "/networks/create",
            {"Name": name, "Driver": "bridge", "Internal": True, "Labels": labels},
        )

    def networks(self, labels: Sequence[str]) -> list[Network]:
        filters = quote(json.dumps({"label": list(labels)}))
        listed = self._call("GET", f"/networks?filters={filters}")
        return [Network(item["Name"], item.get("Labels") or {}) for item in listed]

    def connect(self, network: str, container: str, alias: str) -> None:
        self._call(
            "POST",
            f"/networks/{quote(network)}/connect",
            {"Container": container, "EndpointConfig": {"Aliases": [alias]}},
        )

    def disconnect(self, network: str, container: str) -> None:
        self._call(
            "POST",
            f"/networks/{quote(network)}/disconnect",
            {"Container": container, "Force": True},
            missing=True,
        )

    def remove_network(self, name: str) -> None:
        self._call("DELETE", f"/networks/{quote(name)}", missing=True)
