# SPDX-License-Identifier: AGPL-3.0-or-later
"""The API service skeleton (WP-M1-03, acceptance criteria 1 to 4)."""

import json
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest
from datalab_api.__main__ import main
from datalab_api.app import build
from datalab_api.settings import ApiSettings
from datalab_common import config
from fastapi.testclient import TestClient

PLANTED = "Planted-Secret-5521"


def settings(storage: Path) -> ApiSettings:
    return config.load(ApiSettings, {"DL_STORAGE_PATH": str(storage)})


@pytest.mark.req("NFR-OPS-004")
def test_the_api_answers_its_health_checks(tmp_path: Path) -> None:
    client = TestClient(build(settings(tmp_path / "storage")))
    assert client.get("/healthz").json() == {"status": "ok"}
    assert client.get("/readyz").json() == {"status": "ready", "checks": {"storage": "ok"}}


@pytest.mark.req("NFR-OPS-004")
def test_the_api_is_not_ready_without_its_storage_volume(tmp_path: Path) -> None:
    app = build(settings(tmp_path / "storage"))
    shutil.rmtree(tmp_path / "storage")  # the volume is unmounted
    response = TestClient(app).get("/readyz")
    assert (response.status_code, response.json()["checks"]) == (503, {"storage": "failed"})


@pytest.mark.req("NFR-OPS-003")
def test_the_api_reads_the_storage_path() -> None:
    assert config.load(ApiSettings, {}).storage_path == Path("/var/lib/datalab/storage")
    with pytest.raises(config.ConfigurationError, match="DL_STORAGE_PATH"):
        config.load(ApiSettings, {"DL_STORAGE_PATH": "relative"})


@pytest.mark.req("NFR-OPS-003")
def test_an_invalid_value_stops_the_api_naming_the_variable(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("DL_HTTP_PORT", PLANTED)
    monkeypatch.setenv("DL_STORAGE_PATH", PLANTED)
    assert main() == 2
    out = capsys.readouterr()
    assert out.err.splitlines() == [
        "DataLab api cannot start: invalid configuration",
        "  DL_HTTP_PORT: must be a port number from 1 to 65535",
        "  DL_STORAGE_PATH: must be an absolute path",
    ]
    assert PLANTED not in out.err + out.out


def test_an_unusable_storage_volume_stops_the_api(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("not a folder", encoding="utf-8")
    monkeypatch.setenv("DL_STORAGE_PATH", str(blocker / "storage"))
    assert main() == 1
    line = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert (line["event"], line["level"]) == ("service.start_failed", "error")
    assert str(blocker) not in json.dumps(line)


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
        return port


@pytest.mark.req("NFR-OPS-004")
@pytest.mark.req("NFR-OPS-005")
def test_the_api_process_starts_and_serves_health_metrics_and_logs(tmp_path: Path) -> None:
    http_port, metrics_port = free_port(), free_port()
    environment = {
        "PATH": os.environ.get("PATH", ""),
        "DL_HTTP_PORT": str(http_port),
        "DL_METRICS_PORT": str(metrics_port),
        "DL_STORAGE_PATH": str(tmp_path / "storage"),
    }
    process = subprocess.Popen(
        [sys.executable, "-m", "datalab_api"],
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        deadline = time.monotonic() + 20
        while True:
            try:
                health = httpx.get(
                    f"http://127.0.0.1:{http_port}/healthz",
                    timeout=1,
                    headers={"X-DL-Request-Id": "4bf92f3577b34da6a3ce929d0e0e4736"},
                )
                break
            except httpx.TransportError:
                if time.monotonic() > deadline or process.poll() is not None:
                    raise
                time.sleep(0.1)
        assert health.json() == {"status": "ok"}
        assert httpx.get(f"http://127.0.0.1:{http_port}/readyz", timeout=1).status_code == 200
        assert "server" not in health.headers
        missing = httpx.get(
            f"http://127.0.0.1:{http_port}/no-such-page",
            timeout=1,
            headers={"X-DL-Request-Id": "4bf92f3577b34da6a3ce929d0e0e4736"},
        )
        assert missing.json()["reference"] == "4bf92f3577b34da6a3ce929d0e0e4736"
        metrics = httpx.get(f"http://127.0.0.1:{metrics_port}/", timeout=1)
        assert "datalab_api_http_requests_total" in metrics.text
    finally:
        process.terminate()
        out, err = process.communicate(timeout=20)
    lines = [json.loads(line) for line in out.splitlines()]
    assert err == ""
    assert {line["service"] for line in lines} == {"api"}
    assert any(line["correlation_id"] == "4bf92f3577b34da6a3ce929d0e0e4736" for line in lines)


def test_a_valid_configuration_starts_the_servers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    started: list[ApiSettings] = []

    async def fake_serve(app: object, loaded: ApiSettings) -> None:
        started.append(loaded)

    monkeypatch.setattr("datalab_common.server.serve", fake_serve)
    monkeypatch.setenv("DL_STORAGE_PATH", str(tmp_path / "storage"))
    assert main() == 0
    assert started[0].storage_path == tmp_path / "storage"


def test_running_the_module_exits_with_the_status_of_main(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import runpy

    async def fake_serve(app: object, loaded: ApiSettings) -> None:
        return None

    monkeypatch.setattr("datalab_common.server.serve", fake_serve)
    monkeypatch.setenv("DL_STORAGE_PATH", str(tmp_path / "storage"))
    with pytest.raises(SystemExit) as exited:
        # By path: the module is already imported by this file, under its own name.
        runpy.run_path(str(Path(main.__code__.co_filename)), run_name="__main__")
    assert exited.value.code == 0
