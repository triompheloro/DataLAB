# SPDX-License-Identifier: AGPL-3.0-or-later
"""Installing DataLab with the operator tool (WP-M1-05, acceptance criteria 1, 4, 5 and 7)."""

import importlib.util
import json
import ssl
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import httpx
import pytest
from datalab_common.testing_stack import Stack

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "deploy/cli/datalab_operator.py"
LONG_RUNNING = {"gateway", "api", "sync", "postgres", "valkey"}


def https(stack: Stack) -> httpx.Client:
    return httpx.Client(verify=ssl.create_default_context(cafile=str(stack.authority)), timeout=10)


@pytest.mark.req("NFR-OPS-001")
def test_install_ends_with_every_service_healthy_and_prints_the_address(stack: Stack) -> None:
    assert "DataLab is running: https://localhost/" in stack.install_output
    states = {entry["Service"]: entry for entry in stack.containers()}
    assert {
        name for name in LONG_RUNNING if states[name].get("Health") == "healthy"
    } == LONG_RUNNING
    assert (states["migrate"]["State"], states["migrate"]["ExitCode"]) == ("exited", 0)
    status = stack.tool("status")
    assert status.returncode == 0


@pytest.mark.req("NFR-OPS-001")
@pytest.mark.req("NFR-SEC-001")
def test_the_api_answers_through_the_gateway_over_https(stack: Stack) -> None:
    with https(stack) as client:
        response = client.get("https://localhost/healthz")
    assert (response.status_code, response.json()) == (200, {"status": "ok"})
    assert response.headers["strict-transport-security"].startswith("max-age=")
    assert len(response.headers["x-dl-request-id"]) == 32
    assert "via" not in response.headers
    assert "server" not in response.headers


def test_running_install_again_keeps_the_configuration_and_the_secrets(stack: Stack) -> None:
    before = stack.secret("api/database_password")
    again = stack.tool("install")
    assert "Secrets: kept from the existing installation." in again.stdout
    assert stack.secret("api/database_password") == before


@pytest.mark.req("NFR-SEC-032")
def test_no_container_runs_as_root_and_every_root_file_system_is_read_only(stack: Stack) -> None:
    for entry in stack.containers():
        inspected = json.loads(stack.docker("inspect", str(entry["ID"])).stdout)[0]
        assert inspected["Config"]["User"] == "10001:10001", entry["Service"]
        assert inspected["HostConfig"]["ReadonlyRootfs"] is True, entry["Service"]
        assert inspected["HostConfig"]["CapDrop"] == ["ALL"], entry["Service"]
        if entry["State"] == "running":
            assert stack.docker("exec", str(entry["ID"]), "id", "-u").stdout.strip() == "10001"
            written = stack.docker("exec", str(entry["ID"]), "touch", "/written", check=False)
            assert written.returncode != 0, entry["Service"]


SECRET_FILES = (
    "postgres/superuser_password",
    "postgres/owner_password",
    "postgres/services_password",
    "valkey/password",
)


@pytest.mark.req("NFR-SEC-035")
def test_no_secret_appears_in_the_compose_file_the_configuration_or_the_logs(
    stack: Stack,
) -> None:
    values = [stack.secret(name) for name in SECRET_FILES]
    assert all(len(value) >= 32 for value in values)
    exposed = "\n".join(
        [
            (ROOT / "deploy/compose/compose.yaml").read_text(encoding="utf-8"),
            stack.env_file.read_text(encoding="utf-8"),
            stack.compose("config").stdout,
            stack.compose("logs", "--no-color").stdout,
            stack.install_output,
        ]
    )
    for value in values:
        assert value not in exposed


def operator_tool() -> ModuleType:
    """The operator tool, loaded from its file for its secret generation."""
    spec = importlib.util.spec_from_file_location("datalab_operator", TOOL)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def generate(folder: Path) -> dict[str, bytes]:
    folder.mkdir()
    operator_tool().generate(folder, "localhost", "self-signed")
    current = (folder / "api/keys/master/current").read_text(encoding="utf-8").strip()
    # The master key's file is named after its random id: compared under one name.
    return {
        str(path.relative_to(folder)).replace(current, "MASTER"): path.read_bytes()
        for path in sorted(folder.rglob("*"))
        if path.is_file()
    }


@pytest.mark.req("NFR-SEC-035")
def test_two_installations_generate_different_secrets(tmp_path: Path) -> None:
    first, second = generate(tmp_path / "first"), generate(tmp_path / "second")
    assert set(first) == set(second)
    shared = {"authority.pem", ".installed"}
    assert first["api/keys/master/current"] != second["api/keys/master/current"]
    for name in set(first) - shared:
        if name.endswith("ca.pem"):
            continue  # each folder's copy of its own installation's authority
        assert first[name] != second[name], name
    assert first["authority.pem"] != second["authority.pem"]


def doctor(env_file: Path, *extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - the repository's tool with fixed arguments
        [sys.executable, str(TOOL), "--env-file", str(env_file), "doctor", *extra],
        capture_output=True,
        text=True,
        check=False,
    )


def test_doctor_reports_the_tls_mode_and_the_allowed_ranges(stack: Stack) -> None:
    result = doctor(stack.env_file)
    assert "TLS mode: self-signed" in result.stdout
    assert "Allowed client ranges: 10.0.0.0/8 172.16.0.0/12 192.168.0.0/16" in result.stdout
    assert "include public addresses" not in result.stdout


@pytest.mark.req("NFR-SEC-036")
def test_doctor_warns_when_the_ranges_include_public_addresses(tmp_path: Path) -> None:
    env_file = tmp_path / "datalab.env"
    env_file.write_text(
        "DL_HOSTNAME=localhost\nDL_TLS_MODE=provided\n"
        "DL_ALLOWED_CLIENT_RANGES=10.0.0.0/8,8.8.8.0/24 0.0.0.0/0\n",
        encoding="utf-8",
    )
    result = doctor(env_file)
    assert "TLS mode: provided" in result.stdout
    assert "include public addresses: 8.8.8.0/24 0.0.0.0/0" in result.stdout
    assert result.returncode == 1
