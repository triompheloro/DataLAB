# SPDX-License-Identifier: AGPL-3.0-or-later
"""The sandbox in the installed stack (WP-M1-43; NFR-SEC-020, NFR-SEC-021, T-SBX-02, T-SBX-03;
#185, decisions 6 to 8): the launcher runs beside the other services with the sandbox images by
digest, a task sandbox started by the API service reaches the sandbox listener with its token, and
the launcher's certificates are issued to an installation made before it.
"""

import importlib.util
import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from datalab_common.testing_stack import Stack

ROOT = Path(__file__).resolve().parents[2]
IMAGES = re.compile(r"^DL_LAUNCHER_IMAGES=base=sha256:[0-9a-f]{64},parser=sha256:[0-9a-f]{64}$")

# Run inside the API container, as the service itself would: starts a task sandbox for a user,
# runs the built-in task, and prints its result with the audit events written.
TASK = r"""
import asyncio, json, uuid
from datalab_api.auth import service as auth
from datalab_api.db import tables
from datalab_api.documents import service as documents
from datalab_api.sandbox_api import service as sandbox_api
from datalab_api.settings import ApiSettings
from datalab_common import config, tls
from datalab_common.clock import SystemClock
from datalab_common.database import CREDENTIAL_FILE, Database, DatabaseSettings
from sqlalchemy import select

async def main():
    settings = config.load(ApiSettings)
    password = config.read_secret(settings.secrets_path, CREDENTIAL_FILE)
    database = Database.connect(
        config.load(DatabaseSettings), password, tls=tls.client_context(settings.secrets_path)
    )
    signing = documents.Signing(
        keys=auth.signed.SigningKeys.load(settings.secrets_path),
        issuer=f"https://{settings.hostname}",
    )
    launcher = sandbox_api.LauncherClient.connect(settings.launcher_url, settings.secrets_path)
    sandboxes = sandbox_api.Sandboxes(
        signing, SystemClock(), launcher, dict(settings.launcher_images)
    )
    user, workspace, thing = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    result = await sandboxes.run_task(
        database, user_id=user, workspace_id=workspace, object_id=thing
    )
    async with database.transaction() as connection:
        rows = (await connection.execute(
            select(tables.audit_event).where(tables.audit_event.c.object_id == thing)
            .order_by(tables.audit_event.c.seq)
        )).all()
    print(json.dumps({
        "result": result.result,
        "context": result.context,
        "sandbox_id": str(result.sandbox_id),
        "user": str(user), "workspace": str(workspace), "object": str(thing),
        "events": [[row.event, row.details, row.auth] for row in rows],
    }))
    await launcher.close()
    await database.close()

asyncio.run(main())
"""


def listed(stack: Stack, kind: str) -> str:
    """The containers or networks of this installation that the launcher made."""
    arguments = {"container": ("ps", "-aq"), "network": ("network", "ls", "-q")}[kind]
    label = f"label=datalab.installation={stack.project}"
    return stack.docker(*arguments, "--filter", label).stdout.strip()


@pytest.mark.req("NFR-SEC-020")
@pytest.mark.req("NFR-OPS-001")
def test_the_launcher_runs_healthy_in_the_stack_with_the_images_by_digest(stack: Stack) -> None:
    states = {entry["Service"]: entry for entry in stack.containers()}
    assert states["launcher"].get("Health") == "healthy"
    # The images are not run by Compose, and the install wrote their digests for the launcher.
    for name in ("sandbox-base", "sandbox-parser"):
        assert name not in states
    configuration = stack.env_file.read_text(encoding="utf-8").splitlines()
    assert any(IMAGES.fullmatch(line) for line in configuration)
    status = stack.tool("status")
    assert "launcher" in status.stdout
    assert status.returncode == 0


@pytest.mark.req("NFR-SEC-020")
@pytest.mark.req("NFR-SEC-021")
@pytest.mark.req("T-SBX-03")
def test_a_task_sandbox_started_by_the_api_service_reaches_the_listener_with_its_token(
    stack: Stack,
) -> None:
    done = stack.compose("exec", "-T", "api", "python", "-c", TASK, check=False)
    assert done.returncode == 0, (
        done.stderr + stack.compose("logs", "launcher", "--tail", "20").stdout
    )
    found: dict[str, Any] = json.loads(done.stdout.strip().splitlines()[-1])
    # The sandbox, on its own network, called the listener with the token it was given, and the
    # listener told it whom it runs for.
    assert found["result"] == "pong"
    assert found["context"] == {
        "user_id": found["user"],
        "workspace_id": found["workspace"],
        "object_id": found["object"],
        "sandbox_id": found["sandbox_id"].replace("-", ""),
    }
    assert [(event, auth) for event, _, auth in found["events"]] == [
        ("sandbox.started", "service"),
        ("sandbox.stopped", "service"),
    ]
    assert found["events"][1][1]["reason"] == "requested"
    # Stopped afterwards: no container and no network of the installation is left.
    assert listed(stack, "container") == ""
    assert listed(stack, "network") == ""


@pytest.mark.req("T-SBX-02")
def test_the_launcher_holds_the_runtime_socket_and_the_api_service_does_not(stack: Stack) -> None:
    def mounts(service: str) -> str:
        found = stack.docker(
            "inspect",
            "--format",
            "{{range .Mounts}}{{.Source}} {{end}}",
            f"{stack.project}-{service}-1",
        )
        return found.stdout

    assert "/var/run/docker.sock" in mounts("launcher")
    assert "/var/run/docker.sock" not in mounts("api")


def operator() -> Any:
    spec = importlib.util.spec_from_file_location(
        "datalab_operator", ROOT / "deploy/cli/datalab_operator.py"
    )
    assert spec is not None
    assert spec.loader is not None
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


def verifies(authority: Path, certificate: Path) -> bool:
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


@pytest.mark.req("NFR-SEC-020")
@pytest.mark.req("T-LCH-02")
def test_an_installation_made_before_the_launcher_is_issued_its_certificates(
    stack: Stack, tmp_path: Path
) -> None:
    tool = operator()
    context = tool.Context(stack.env_file, stack.project)
    # Nothing to do for an installation that has them.
    assert tool.ensure_launcher_secrets(context) is False
    volume = f"{stack.project}_secrets:/run/secrets/datalab"
    stack.docker(
        "run",
        "--rm",
        "--network",
        "none",
        "--entrypoint",
        "sh",
        "-v",
        volume,
        "datalab/api:dev",
        "-c",
        "rm -rf /run/secrets/datalab/launcher /run/secrets/datalab/api/launcher-client",
    )
    assert tool.ensure_launcher_secrets(context) is True
    callers = tmp_path / "callers.pem"
    callers.write_text(stack.secret("launcher/tls/callers.pem"), encoding="utf-8")
    for name in ("api/launcher-client", "launcher/tls/probe"):
        certificate = tmp_path / (name.replace("/", "-") + ".pem")
        certificate.write_text(stack.secret(f"{name}/cert.pem"), encoding="utf-8")
        assert verifies(callers, certificate), name
    # The gateway's and the API's own certificates are still not the launcher's callers.
    other = tmp_path / "api.pem"
    other.write_text(stack.secret("api/tls/cert.pem"), encoding="utf-8")
    assert not verifies(callers, other)
    # The services read their certificates at start: after the upgrade they are started again, and
    # the task kind works with the new ones.
    stack.compose("restart", "launcher", "api")
    stack.compose("up", "--detach", "--wait", "api", "launcher")
    again = stack.compose("exec", "-T", "api", "python", "-c", TASK, check=False)
    assert again.returncode == 0, again.stderr
    assert json.loads(again.stdout.strip().splitlines()[-1])["result"] == "pong"
