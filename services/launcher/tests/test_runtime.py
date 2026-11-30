# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Docker Engine client, against a server that answers like the engine (T-LCH-02)."""

import json
import socketserver
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any

import pytest
from datalab_launcher.runtime import Docker, RuntimeFailureError

CALLS: list[tuple[str, str, bytes]] = []
ANSWERS: dict[tuple[str, str], tuple[int, Any]] = {}


class Handler(BaseHTTPRequestHandler):
    def handle_one(self) -> None:
        size = int(self.headers.get("Content-Length", 0))
        CALLS.append((self.command, self.path, self.rfile.read(size)))
        status, body = ANSWERS.get((self.command, self.path.split("?")[0]), (204, None))
        data = (
            body
            if isinstance(body, bytes)
            else json.dumps(body).encode()
            if body is not None
            else b""
        )
        self.send_response(status)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = do_DELETE = handle_one  # noqa: N815

    def log_message(self, format: str, *args: object) -> None:
        return


class UnixServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True

    def get_request(self) -> tuple[Any, Any]:
        request, _ = super().get_request()
        return request, ("local", 0)


@pytest.fixture
def docker(tmp_path: Path) -> Iterator[Docker]:
    CALLS.clear()
    ANSWERS.clear()
    socket_path = tmp_path / "docker.sock"
    server = UnixServer(str(socket_path), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield Docker(socket_path)
    server.shutdown()
    server.server_close()


@pytest.mark.req("NFR-SEC-020")
def test_create_start_and_remove_use_the_engine_api(docker: Docker) -> None:
    ANSWERS[("POST", "/containers/create")] = (201, {"Id": "x"})
    docker.create("datalab-sandbox-1", {"Image": "sha256:aa"})
    docker.start("datalab-sandbox-1")
    docker.remove("datalab-sandbox-1")
    assert [(c[0], c[1]) for c in CALLS] == [
        ("POST", "/containers/create?name=datalab-sandbox-1"),
        ("POST", "/containers/datalab-sandbox-1/start"),
        ("DELETE", "/containers/datalab-sandbox-1?force=true&v=true"),
    ]
    assert json.loads(CALLS[0][2]) == {"Image": "sha256:aa"}


@pytest.mark.req("NFR-SEC-020")
def test_get_and_list_read_state_and_labels(docker: Docker) -> None:
    state = {"Status": "exited", "OOMKilled": True, "ExitCode": 137}
    ANSWERS[("GET", "/containers/datalab-sandbox-1/json")] = (
        200,
        {"Name": "/datalab-sandbox-1", "State": state, "Config": {"Labels": {"a": "b"}}},
    )
    found = docker.get("datalab-sandbox-1")
    assert found is not None
    assert (found.status, found.oom_killed, found.labels) == ("exited", True, {"a": "b"})
    assert found.exit_code == 137
    assert found.address is None
    ANSWERS[("GET", "/containers/addressed/json")] = (
        200,
        {
            "State": {"Status": "running"},
            "Config": {},
            "NetworkSettings": {"Networks": {"n": {"IPAddress": "172.30.0.2"}}},
        },
    )
    addressed = docker.get("addressed")
    assert addressed is not None
    assert addressed.address == "172.30.0.2"
    ANSWERS[("GET", "/containers/missing/json")] = (404, {"message": "no such container"})
    assert docker.get("missing") is None
    ANSWERS[("GET", "/containers/json")] = (
        200,
        [{"Names": ["/datalab-sandbox-1"], "State": "running", "Labels": {"datalab.sandbox": "1"}}],
    )
    (listed,) = docker.containers(["datalab.sandbox", "datalab.installation=datalab"])
    assert (listed.name, listed.status, listed.oom_killed) == (
        "datalab-sandbox-1",
        "running",
        False,
    )
    assert "filters=" in CALLS[-1][1]


@pytest.mark.req("NFR-SEC-020")
def test_usage_is_cpu_seconds_and_the_highest_memory_the_engine_reports(docker: Docker) -> None:
    ANSWERS[("GET", "/containers/c/stats")] = (
        200,
        {
            "cpu_stats": {"cpu_usage": {"total_usage": 2_500_000_000}},
            "memory_stats": {"usage": 5000, "max_usage": 7000},
        },
    )
    assert docker.usage("c") == (2.5, 7000)
    ANSWERS[("GET", "/containers/c/stats")] = (
        200,
        {"cpu_stats": {"cpu_usage": {"total_usage": 1}}, "memory_stats": {"usage": 5000}},
    )
    assert docker.usage("c") == (1e-9, 5000)


@pytest.mark.req("T-LCH-02")
def test_an_engine_error_is_a_failure_without_its_message(docker: Docker) -> None:
    ANSWERS[("POST", "/containers/create")] = (500, {"message": "secret detail"})
    with pytest.raises(RuntimeFailureError) as raised:
        docker.create("n", {})
    assert "secret detail" not in str(raised.value)


@pytest.mark.req("T-LCH-02")
def test_a_missing_socket_is_a_failure(tmp_path: Path) -> None:
    with pytest.raises(RuntimeFailureError):
        Docker(tmp_path / "none.sock").start("n")


def frame(text: str) -> bytes:
    data = text.encode()
    return b"\x01\x00\x00\x00" + len(data).to_bytes(4, "big") + data


@pytest.mark.req("NFR-SEC-020")
def test_logs_are_read_from_the_framed_standard_output(docker: Docker) -> None:
    ANSWERS[("GET", "/containers/c/logs")] = (200, frame("one\n") + frame('{"result": 1}\n'))
    assert docker.logs("c") == 'one\n{"result": 1}\n'
    assert "stdout=1" in CALLS[-1][1]
    assert "stderr=0" in CALLS[-1][1]
    ANSWERS[("GET", "/containers/c/logs")] = (200, frame("x" * 100_000))
    assert len(docker.logs("c")) <= 65536


@pytest.mark.req("NFR-SEC-020")
def test_a_network_is_internal_labelled_and_joined_by_alias(docker: Docker) -> None:
    labels = {"datalab.sandbox": "1", "datalab.installation": "datalab"}
    docker.create_network("n", labels)
    docker.connect("n", "api", "sandbox-api")
    docker.disconnect("n", "api")
    docker.remove_network("n")
    assert [(c[0], c[1]) for c in CALLS] == [
        ("POST", "/networks/create"),
        ("POST", "/networks/n/connect"),
        ("POST", "/networks/n/disconnect"),
        ("DELETE", "/networks/n"),
    ]
    assert json.loads(CALLS[0][2]) == {
        "Name": "n",
        "Driver": "bridge",
        "Internal": True,
        "Labels": labels,
    }
    assert json.loads(CALLS[1][2]) == {
        "Container": "api",
        "EndpointConfig": {"Aliases": ["sandbox-api"]},
    }
    assert json.loads(CALLS[2][2]) == {"Container": "api", "Force": True}


@pytest.mark.req("NFR-SEC-020")
def test_networks_are_listed_by_label_and_a_missing_one_is_not_an_error(docker: Docker) -> None:
    ANSWERS[("GET", "/networks")] = (200, [{"Name": "n", "Labels": {"datalab.sandbox": "1"}}])
    (found,) = docker.networks(["datalab.sandbox", "datalab.installation=datalab"])
    assert (found.name, found.labels) == ("n", {"datalab.sandbox": "1"})
    assert "filters=" in CALLS[-1][1]
    ANSWERS[("DELETE", "/networks/gone")] = (404, {"message": "no such network"})
    docker.remove_network("gone")
