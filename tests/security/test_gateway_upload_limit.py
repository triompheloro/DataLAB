# SPDX-License-Identifier: AGPL-3.0-or-later
"""The gateway's body limit: 1 MiB everywhere, except for a part of an upload (WP-M2-03;
NFR-SEC-008, T-NET-06, FR-PREP-001). The request-body directives of the real Caddyfile are run by
the pinned Caddy image in front of a small upstream that reads each body."""

import http.server
import re
import shutil
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CADDYFILE = (ROOT / "images/gateway/Caddyfile").read_text(encoding="utf-8")
DOCKER = shutil.which("docker") or "docker"
UPLOAD = "01900000-0000-7000-8000-000000000001"
MIB = 1024 * 1024


def free_port() -> int:
    with socket.socket() as found:
        found.bind(("127.0.0.1", 0))
        return int(found.getsockname()[1])


class Upstream(http.server.BaseHTTPRequestHandler):
    def handle_any(self) -> None:
        remaining = int(self.headers.get("Content-Length", 0))
        while remaining > 0:
            remaining -= len(self.rfile.read(min(remaining, 65536)))
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_PUT(self) -> None:
        self.handle_any()

    def do_POST(self) -> None:
        self.handle_any()

    def log_message(self, format: str, *args: object) -> None:
        return


@pytest.mark.req("NFR-SEC-008")
def test_the_caddyfile_has_one_part_matcher_and_keeps_one_mebibyte_elsewhere() -> None:
    assert len(re.findall(r"request_body @upload_part \{\s*max_size 128MiB", CADDYFILE)) == 1
    assert len(re.findall(r"request_body @not_upload_part \{\s*max_size 1MiB", CADDYFILE)) == 1
    assert not re.search(r"^\s*request_body \{", CADDYFILE, re.MULTILINE)


@pytest.fixture(scope="module")
def gateway(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    start, end = CADDYFILE.index("\t@upload_part {"), CADDYFILE.index("\timport problems")
    upstream_port, port = free_port(), free_port()
    folder = tmp_path_factory.mktemp("caddy")
    (folder / "Caddyfile").write_text(
        "{\n\tadmin off\n}\n"
        f":{port} {{\n{CADDYFILE[start:end]}\troute {{\n\t\trespond @upload_non_canonical 400\n"
        f"\t\treverse_proxy 127.0.0.1:{upstream_port}\n\t}}\n}}\n",
        encoding="utf-8",
    )
    server = http.server.ThreadingHTTPServer(("127.0.0.1", upstream_port), Upstream)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    image = re.search(r"^FROM (caddy\S+)", (ROOT / "images/gateway/Dockerfile").read_text(), re.M)
    assert image is not None
    name = f"datalab-test-caddy-{uuid.uuid4().hex[:8]}"
    subprocess.run(  # noqa: S603 - fixed docker command of the test
        [
            DOCKER,
            "run",
            "--rm",
            "-d",
            "--name",
            name,
            "--network",
            "host",
            "-v",
            f"{folder / 'Caddyfile'}:/etc/caddy/Caddyfile:ro",
            image[1],
        ],
        check=True,
        capture_output=True,
        timeout=300,
    )
    try:
        for _ in range(100):
            with socket.socket() as probe:
                if probe.connect_ex(("127.0.0.1", port)) == 0:
                    break
            time.sleep(0.1)
        yield f"http://127.0.0.1:{port}"
    finally:
        subprocess.run([DOCKER, "rm", "-f", name], check=False, capture_output=True)  # noqa: S603
        server.shutdown()


def send(base: str, method: str, path: str, size: int) -> int:
    request = urllib.request.Request(  # noqa: S310 - the test's own local gateway
        base + path, data=b"\0" * size, method=method
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as answer:  # noqa: S310
            return int(answer.status)
    except urllib.error.HTTPError as error:
        return error.code


@pytest.mark.req("NFR-SEC-008")
@pytest.mark.req("FR-PREP-001")
@pytest.mark.parametrize(
    ("method", "path", "size", "status"),
    [
        ("PUT", f"/api/v1/uploads/{UPLOAD}/parts/1", 16 * MIB, 200),
        ("PUT", f"/api/v1/uploads/{UPLOAD}/parts/9999", 127 * MIB, 200),
        ("PUT", f"/api/v1/uploads/{UPLOAD}/parts/1", 129 * MIB, 413),
        ("POST", f"/api/v1/uploads/{UPLOAD}/parts/1", 2 * MIB, 413),
        ("PUT", f"/api/v1/uploads/{UPLOAD}/complete", 2 * MIB, 413),
        ("PUT", "/api/v1/uploads/x/parts/1", 2 * MIB, 413),
        ("PUT", f"/api/v1/uploads/{UPLOAD}/parts/1/extra", 2 * MIB, 413),
        ("POST", "/api/v1/uploads", 2 * MIB, 413),
        ("POST", "/api/v1/uploads", MIB, 200),
        ("PUT", f"/api/v1/uploads//{UPLOAD}/parts/1", 1024, 400),
        ("PUT", f"/api/v1/uploads/./{UPLOAD}/parts/1", 1024, 400),
        ("PUT", f"/api/v1/uploads/x/../{UPLOAD}/parts/1", 1024, 400),
        ("PUT", f"/api/v1/uploads/{UPLOAD}/parts/1/..", 1024, 400),
    ],
)
def test_the_body_limit_by_route(
    gateway: str, method: str, path: str, size: int, status: int
) -> None:
    assert send(gateway, method, path, size) == status


@pytest.mark.req("NFR-SEC-008")
def test_the_largest_part_the_settings_allow_fits_the_gateway_cap() -> None:
    from datalab_api.prepare import files
    from datalab_api.settings import byte_count

    largest_file = byte_count(str(1024**4))
    assert largest_file == 1024**4
    with pytest.raises(Exception, match="bytes"):
        byte_count(str(1024**4 + 1))
    biggest_part = files.part_size(largest_file)
    cap = re.search(r"request_body @upload_part \{\s*max_size (\d+)MiB", CADDYFILE)
    assert cap is not None
    assert biggest_part <= int(cap[1]) * MIB
    assert files.part_count(largest_file, biggest_part) <= files.MAX_PARTS
