# SPDX-License-Identifier: AGPL-3.0-or-later
"""Who can call the launcher, and the only holder of the runtime socket (WP-M1-23, criteria 5 and 7;
NFR-SEC-001, NFR-SEC-020, T-LCH-02).
"""

import asyncio
import json
import os
import shutil
import socket
import ssl
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import httpx
import pytest
from datalab_common import config, server
from datalab_common.clock import SystemClock
from datalab_common.testing import issue_certificates
from datalab_launcher.app import build
from datalab_launcher.runtime import Container
from datalab_launcher.service import Launcher
from datalab_launcher.settings import LauncherSettings

ROOT = Path(__file__).resolve().parents[2]
ENVIRONMENT = {**os.environ, "DATALAB_ENV_FILE": str(ROOT / "deploy/compose/datalab.env.example")}


def compose_definition() -> dict[str, Any]:
    """The Compose definition with every profile, as Compose resolves it."""
    done = subprocess.run(  # noqa: S603 - fixed arguments
        [
            shutil.which("docker") or "docker",
            "compose",
            "--file",
            str(ROOT / "deploy/compose/compose.yaml"),
            "--profile",
            "*",
            "config",
            "--format",
            "json",
        ],
        capture_output=True,
        check=True,
        env=ENVIRONMENT,
        text=True,
        timeout=60,
    )
    definition: dict[str, Any] = json.loads(done.stdout)
    return definition


COMPOSE = compose_definition()
SOCKET = "docker.sock"


class NoContainers:
    def create(self, name: str, spec: dict[str, Any]) -> None:
        raise AssertionError("a refused call never reaches the runtime")

    def containers(self, labels: Sequence[str]) -> list[Container]:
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
    # `gateway` is another service of the installation, with a certificate of its authority.
    issue_certificates(tmp_path / "ours", ["launcher", "gateway"])
    issue_certificates(tmp_path / "callers", ["api", "worker"])
    issue_certificates(tmp_path / "other", ["api"])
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
                context.load_cert_chain(str(certificate / "cert.pem"), str(certificate / "key.pem"))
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
    holders = [
        name for name, service in COMPOSE["services"].items() if mounts_runtime_socket(service)
    ]
    assert holders == ["launcher"]
    for name, service in COMPOSE["services"].items():
        assert not service.get("privileged"), name
        assert service.get("pid") != "host", name
        assert service.get("network_mode") != "host", name


@pytest.mark.req("NFR-SEC-032")
@pytest.mark.req("T-SBX-02")
def test_the_launcher_is_hardened_and_no_service_is_on_a_shared_sandbox_network() -> None:
    launcher = COMPOSE["services"]["launcher"]
    assert launcher["read_only"] is True
    assert launcher["cap_drop"] == ["ALL"]
    assert "no-new-privileges:true" in launcher["security_opt"]
    assert list(launcher["networks"]) == ["internal"]
    # Each task sandbox has a network of its own, made by the launcher (#185, decision 6): the
    # Compose file declares none, and no service of it is on one.
    assert "sandbox" not in COMPOSE["networks"]
    assert all("sandbox" not in s.get("networks", {}) for s in COMPOSE["services"].values())
    # The sandbox images are built with the stack and never run by it.
    for name in ("sandbox-base", "sandbox-parser"):
        image = COMPOSE["services"][name]
        assert image["network_mode"] == "none"
        assert image["deploy"]["replicas"] == 0


@pytest.mark.req("NFR-OPS-001")
def test_the_launcher_has_a_health_check_and_the_name_of_its_installation() -> None:
    launcher = COMPOSE["services"]["launcher"]
    assert launcher["healthcheck"]["test"] == [
        "CMD",
        "python",
        "-m",
        "datalab_launcher.healthcheck",
    ]
    # The compose project, so that no other installation's sandbox is touched (decision 7).
    assert launcher["environment"]["DL_LAUNCHER_INSTALLATION"] == "datalab"
    assert launcher["environment"]["DL_LAUNCHER_API_CONTAINER"] == "datalab-api-1"


def openssl_verifies(authority: Path, certificate: Path) -> bool:
    done = subprocess.run(  # noqa: S603 - fixed arguments
        [
            shutil.which("openssl") or "openssl",
            "verify",
            "-CAfile",
            str(authority),
            str(certificate),
        ],
        capture_output=True,
        check=False,
        timeout=30,
    )
    return done.returncode == 0


@pytest.mark.req("T-LCH-02")
def test_the_installer_issues_the_launcher_only_its_callers_certificates(tmp_path: Path) -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "datalab_operator", ROOT / "deploy/cli/datalab_operator.py"
    )
    assert spec is not None
    assert spec.loader is not None
    operator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(operator)
    operator.generate(tmp_path, "localhost", "self-signed")
    callers = tmp_path / "launcher/tls/callers.pem"
    # The API service's client certificate for the launcher, and the launcher's own probe.
    assert openssl_verifies(callers, tmp_path / "api/launcher-client/cert.pem")
    assert openssl_verifies(callers, tmp_path / "launcher/tls/probe/cert.pem")
    # No other service's certificate, nor the gateway's: they are not callers of the launcher.
    for other in ("api/tls", "sync/tls", "gateway/tls", "migrate/tls", "postgres/tls"):
        assert not openssl_verifies(callers, tmp_path / other / "cert.pem"), other
    # The launcher's own certificate is the installation's, which clients verify.
    assert openssl_verifies(tmp_path / "launcher/tls/ca.pem", tmp_path / "launcher/tls/cert.pem")
