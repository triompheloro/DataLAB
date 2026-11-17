# SPDX-License-Identifier: AGPL-3.0-or-later
"""The container health check of the API image (WP-M1-05)."""

import asyncio
import socket
from pathlib import Path

import pytest
from datalab_api import healthcheck
from datalab_common import server
from datalab_common.testing import issue_certificates
from datalab_common.web import create_app

pytestmark = pytest.mark.anyio


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
        return port


async def check_against(ready: bool, secrets: Path | None, monkeypatch: pytest.MonkeyPatch) -> int:
    async def readiness() -> bool:
        return ready

    port = free_port()
    monkeypatch.setenv("DL_HTTP_PORT", str(port))
    running = server._server(
        create_app("api", readiness={"check": readiness}), port, "warning", secrets
    )
    task = asyncio.create_task(running.serve())
    try:
        while not running.started:
            await asyncio.sleep(0.02)
        return await asyncio.to_thread(healthcheck.main)
    finally:
        running.should_exit = True
        await task


@pytest.mark.req("NFR-OPS-004")
async def test_a_ready_service_passes_over_tls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    issue_certificates(tmp_path, ["api"])
    monkeypatch.setenv("DL_SECRETS_PATH", str(tmp_path / "api"))
    assert await check_against(True, tmp_path / "api", monkeypatch) == 0


async def test_a_service_that_is_not_ready_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DL_INTERNAL_TLS", "off")
    assert await check_against(False, None, monkeypatch) == 1


def test_a_service_that_does_not_answer_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DL_INTERNAL_TLS", "off")
    monkeypatch.setenv("DL_HTTP_PORT", str(free_port()))
    assert healthcheck.main() == 1


def test_an_invalid_configuration_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DL_HTTP_PORT", "0")
    assert healthcheck.main() == 2


def test_running_the_module_exits_with_the_status_of_main(monkeypatch: pytest.MonkeyPatch) -> None:
    import runpy

    monkeypatch.setenv("DL_HTTP_PORT", "0")
    with pytest.raises(SystemExit) as exited:
        runpy.run_path(healthcheck.__file__, run_name="__main__")
    assert exited.value.code == 2


@pytest.mark.req("NFR-SEC-001")
async def test_the_probe_uses_its_own_certificate_when_only_callers_are_accepted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    issue_certificates(tmp_path / "installation", ["api"])
    issue_certificates(tmp_path / "callers", ["api-probe"])
    secrets = tmp_path / "installation" / "api"
    (secrets / "tls" / "callers.pem").write_bytes((tmp_path / "callers" / "ca.pem").read_bytes())
    probe = secrets / "tls" / "probe"
    probe.mkdir()
    for name in ("cert.pem", "key.pem"):
        (probe / name).write_bytes((tmp_path / "callers/api-probe/tls" / name).read_bytes())
    monkeypatch.setenv("DL_SECRETS_PATH", str(secrets))
    assert await check_against(True, secrets, monkeypatch) == 0
