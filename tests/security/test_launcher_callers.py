# SPDX-License-Identifier: AGPL-3.0-or-later
"""Who can call the launcher, and the only holder of the runtime socket (WP-M1-23, criteria 5 and 7;
NFR-SEC-001, NFR-SEC-020, T-LCH-02).
"""

import asyncio
import socket
import ssl
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from datalab_common import config, server
from datalab_common.clock import SystemClock
from datalab_common.testing import issue_certificates
from datalab_launcher.app import build
from datalab_launcher.runtime import Container
from datalab_launcher.service import Launcher
from datalab_launcher.settings import LauncherSettings

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = yaml.safe_load((ROOT / "deploy/compose/compose.yaml").read_text(encoding="utf-8"))
SOCKET = "docker.sock"


class NoContainers:
    def create(self, name: str, spec: dict[str, Any]) -> None:
        raise AssertionError("a refused call never reaches the runtime")

    def containers(self, label: str) -> list[Container]:
        return []


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
        return port


def settings() -> LauncherSettings:
    return config.load(
        LauncherSettings,
        {
            "DL_LAUNCHER_RUNTIME": "development",
            "DL_LAUNCHER_ALLOW_DEVELOPMENT": "on",
            "DL_LAUNCHER_IMAGES": "base=sha256:" + "a" * 64,
        },
    )


@pytest.mark.anyio
@pytest.mark.req("NFR-SEC-020")
@pytest.mark.req("T-LCH-02")
async def test_only_the_certificates_of_the_callers_authority_are_served(tmp_path: Path) -> None:
    issue_certificates(tmp_path / "ours", ["launcher"])
    issue_certificates(tmp_path / "callers", ["api", "worker"])
    issue_certificates(tmp_path / "other", ["api"])
    # Another service of the installation, with a certificate of the installation's authority.
    issue_certificates(tmp_path / "ours", ["gateway"])
    launcher = tmp_path / "ours" / "launcher"
    (launcher / "tls" / "callers.pem").write_bytes((tmp_path / "callers" / "ca.pem").read_bytes())
    port = free_port()
    found = settings()
    app = build(Launcher(NoContainers(), found, SystemClock()), found)  # type: ignore[arg-type]
    running = server._server(app, port, "warning", launcher)
    task = asyncio.create_task(running.serve())
    try:
        while not running.started:
            await asyncio.sleep(0.02)

        def call(certificate: Path | None, method: str = "GET") -> int:
            context = ssl.create_default_context(cafile=str(tmp_path / "ours" / "ca.pem"))
            context.check_hostname = False
            if certificate is not None:
                context.load_cert_chain(
                    str(certificate / "cert.pem"), str(certificate / "key.pem")
                )
            with httpx.Client(verify=context) as client:
                return client.request(
                    method, f"https://127.0.0.1:{port}/v1/sandboxes?workspace_id=w"
                ).status_code

        assert await asyncio.to_thread(call, tmp_path / "callers/api/tls") == 200
        assert await asyncio.to_thread(call, tmp_path / "callers/worker/tls") == 200
        for refused in (
            None,  # no credential
            tmp_path / "ours/gateway/tls",  # a service of the installation, not a caller
            tmp_path / "other/api/tls",  # a stranger
        ):
            with pytest.raises(httpx.HTTPError):
                await asyncio.to_thread(call, refused)
        with pytest.raises(httpx.HTTPError):
            await asyncio.to_thread(lambda: httpx.get(f"http://127.0.0.1:{port}/healthz"))
    finally:
        running.should_exit = True
        await task


@pytest.mark.req("T-LCH-02")
def test_the_launcher_refuses_to_start_without_a_callers_authority(tmp_path: Path) -> None:
    from datalab_launcher.__main__ import check_callers

    issue_certificates(tmp_path, ["launcher"])
    assert check_callers(tmp_path / "launcher") != []
    (tmp_path / "launcher/tls/callers.pem").write_bytes((tmp_path / "ca.pem").read_bytes())
    assert check_callers(tmp_path / "launcher") == []


def mounts_runtime_socket(service: dict[str, Any]) -> bool:
    entries = [*service.get("volumes", []), *service.get("configs", [])]
    return any(
        SOCKET in (entry if isinstance(entry, str) else str(entry.get("source", "")))
        for entry in entries
    )


@pytest.mark.req("NFR-SEC-020")
@pytest.mark.req("T-LCH-02")
def test_only_the_launcher_has_the_container_runtime_socket() -> None:
    holders = [name for name, service in COMPOSE["services"].items() if mounts_runtime_socket(service)]
    assert holders == ["launcher"]
    for name, service in COMPOSE["services"].items():
        assert not service.get("privileged"), name
        assert service.get("pid") != "host", name
        assert service.get("network_mode") != "host", name
        assert "/var/run" not in str(service.get("volumes", [])).replace("/var/run/postgresql", "")


@pytest.mark.req("NFR-SEC-032")
def test_the_launcher_is_hardened_and_the_sandbox_network_has_no_way_out() -> None:
    launcher = COMPOSE["services"]["launcher"]
    assert launcher["read_only"] is True
    assert launcher["cap_drop"] == ["ALL"]
    assert "no-new-privileges:true" in launcher["security_opt"]
    assert launcher["networks"] == ["internal"]
    assert COMPOSE["networks"]["sandbox"]["internal"] is True
    # No other service is on the sandbox network: sandboxes are created by the launcher.
    assert [n for n, s in COMPOSE["services"].items() if "sandbox" in s.get("networks", [])] == []
