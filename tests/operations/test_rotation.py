# SPDX-License-Identifier: AGPL-3.0-or-later
"""`datalab rotate-key master` on an installed stack (WP-M1-09, acceptance criteria 4 and 5)."""

import json
import ssl
import threading

import httpx
import pytest
from datalab_common.testing_stack import Stack

pytestmark = [pytest.mark.req("NFR-SEC-002"), pytest.mark.req("T-STO-06")]

# Run inside the API container, as the API itself reaches the database and the master keys.
SECRETS = r"""
import asyncio, sys, uuid
from pathlib import Path
from datalab_common import config, envelope, tls
from datalab_common.database import CREDENTIAL_FILE, Database, DatabaseSettings
from datalab_api.db import encryption, tables
from sqlalchemy import func, insert, select

async def main(action, *arguments):
    service = config.load(config.ServiceSettings)
    database = Database.connect(
        config.load(DatabaseSettings), config.read_secret(service.secrets_path, CREDENTIAL_FILE),
        tls=tls.client_context(service.secrets_path),
    )
    default = service.secrets_path / envelope.MASTER_FOLDER
    folder = Path(arguments[2]) if len(arguments) > 2 else default
    masters = envelope.MasterKeys.load(folder)
    try:
        async with database.transaction() as connection:
            sealer = envelope.Envelope(masters, encryption.DatabaseKeys(connection))
            if action == "store":
                workspace, record = uuid.uuid7(), uuid.uuid7()
                await connection.execute(insert(tables.workspace).values(id=workspace, name="w"))
                # Secrets are reached in the scope of their workspace (row-level security).
                await connection.execute(
                    select(func.set_config("datalab.workspaces", str(workspace), True)))
                blob = await sealer.encrypt(envelope.Scope(workspace), "value_enc", record,
                                            config.SecretValue(arguments[0]))
                await connection.execute(insert(tables.secret).values(
                    id=record, workspace_id=workspace, name="s", value_enc=blob))
                print(workspace, record)
            elif action == "read":
                workspace, record = uuid.UUID(arguments[0]), uuid.UUID(arguments[1])
                await connection.execute(
                    select(func.set_config("datalab.workspaces", str(workspace), True)))
                blob = (await connection.execute(select(tables.secret.c.value_enc).where(
                    tables.secret.c.id == record))).scalar_one()
                try:
                    value = await sealer.decrypt(
                        envelope.Scope(workspace), "value_enc", record, blob)
                    print(value.reveal())
                except envelope.DecryptionError:
                    print("cannot be decrypted")
            elif action == "masters":
                used = (await connection.execute(
                    select(tables.encryption_key.c.master_key_id).distinct())).scalars()
                print(" ".join(sorted(used)))
    finally:
        await database.close()

asyncio.run(main(*sys.argv[1:]))
"""


def secrets(stack: Stack, *arguments: str) -> str:
    result = stack.compose("exec", "-T", "api", "python", "-c", SECRETS, *arguments)
    return result.stdout.strip()


def rotate(stack: Stack, *arguments: str) -> str:
    result = stack.tool("rotate-key", "master", *arguments, check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout


def recorded_step(stack: Stack) -> str:
    step: str = json.loads(stack.secret("api/keys/master/rotation"))["step"]
    return step


def current_master(stack: Stack) -> str:
    return stack.secret("api/keys/master/current").strip()


def set_current(stack: Stack, key_id: str) -> None:
    """What an operator undoing a step by hand would do: point `current` at another key."""
    stack.docker(
        "run",
        "--rm",
        "--network",
        "none",
        "--entrypoint",
        "sh",
        "-v",
        f"{stack.project}_secrets:/run/secrets/datalab",
        "datalab/api:dev",
        "-c",
        f"cd /run/secrets/datalab/api/keys/master && rm -f current && umask 0377 "
        f"&& echo {key_id} > current",
    )


class Requests(threading.Thread):
    """Requests through the gateway for as long as the rotation runs: none may fail."""

    def __init__(self, stack: Stack) -> None:
        super().__init__(daemon=True)
        self.context = ssl.create_default_context(cafile=str(stack.authority))
        self.done = threading.Event()
        self.statuses: list[int] = []

    def run(self) -> None:
        with httpx.Client(verify=self.context, timeout=10) as client:
            while not self.done.is_set():
                try:
                    self.statuses.append(client.get("https://localhost/healthz").status_code)
                except httpx.HTTPError:
                    self.statuses.append(0)


def test_a_rotation_interrupted_at_every_step_resumes_and_loses_nothing(stack: Stack) -> None:
    first = secrets(stack, "store", "first-planted-value-3301").split()
    before = current_master(stack)
    assert secrets(stack, "masters") == before
    requests = Requests(stack)
    requests.start()

    # Interrupted after each step in turn; each run resumes where the previous one stopped.
    second: list[str] = []
    for step in ("planned", "key-written", "switched"):
        rotate(stack, "--stop-after", step)
        assert recorded_step(stack) == step  # it really stopped there
        assert secrets(stack, "read", *first) == "first-planted-value-3301"
        if step == "key-written":
            second = secrets(stack, "store", "second-planted-value-3302").split()
    finished = rotate(stack)
    requests.done.set()
    requests.join()
    assert requests.statuses
    assert set(requests.statuses) == {200}, "requests failed during the rotation"
    assert "The earlier key" in finished
    after = current_master(stack)
    assert after != before
    assert secrets(stack, "masters") == after
    assert rotate(stack).count("rotated to") == 1  # running it again changes nothing

    # The earlier key is kept until the rotation is confirmed; set it aside to test it alone.
    # A folder of the API container's own temporary file system, not of this host.
    aside = "/tmp/old"  # noqa: S108
    old = f"{aside}/{before}.key"
    stack.compose(
        "exec",
        "-T",
        "api",
        "sh",
        "-c",
        f"mkdir -p {aside} && cp /run/secrets/datalab/keys/master/{before}.key {old} "
        f"&& chmod 0400 {old} && echo {before} > {aside}/current",
    )
    rotate(stack, "--confirm")
    listing = stack.compose("exec", "-T", "api", "ls", "/run/secrets/datalab/keys/master").stdout
    assert f"{before}.key" not in listing
    for stored, value in (
        (first, "first-planted-value-3301"),
        (second, "second-planted-value-3302"),
    ):
        assert secrets(stack, "read", *stored) == value
        assert secrets(stack, "read", *stored, aside) == "cannot be decrypted"


def test_a_rotation_stops_if_the_current_key_was_changed_by_hand(stack: Stack) -> None:
    stored = secrets(stack, "store", "third-planted-value-3303").split()
    before = current_master(stack)
    rotate(stack, "--stop-after", "switched")
    after = current_master(stack)
    set_current(stack, before)  # the operator rolls the switch back by hand
    resumed = stack.tool("rotate-key", "master", check=False)
    assert resumed.returncode == 1
    assert f"the current master key is not {after}" in resumed.stderr
    refused = stack.tool("rotate-key", "master", "--confirm", check=False)
    assert refused.returncode == 1
    # Nothing is lost: both keys are still there, and the secret still decrypts.
    listing = stack.compose("exec", "-T", "api", "ls", "/run/secrets/datalab/keys/master").stdout
    assert f"{before}.key" in listing
    assert f"{after}.key" in listing
    assert secrets(stack, "read", *stored) == "third-planted-value-3303"
    set_current(stack, after)
    rotate(stack)
    rotate(stack, "--confirm")
    assert secrets(stack, "read", *stored) == "third-planted-value-3303"


def test_confirming_without_a_finished_rotation_is_refused(stack: Stack) -> None:
    result = stack.tool("rotate-key", "master", "--confirm", check=False)
    assert result.returncode == 1
    assert "no finished rotation to confirm" in result.stderr


def test_confirming_after_the_current_key_was_rolled_back_deletes_nothing(stack: Stack) -> None:
    stored = secrets(stack, "store", "fourth-planted-value-3304").split()
    before = current_master(stack)
    rotate(stack)
    after = current_master(stack)
    set_current(stack, before)  # rolled back by hand after the re-wrap
    refused = stack.tool("rotate-key", "master", "--confirm", check=False)
    assert refused.returncode == 1
    assert f"the current master key is not {after}" in refused.stderr
    listing = stack.compose("exec", "-T", "api", "ls", "/run/secrets/datalab/keys/master").stdout
    assert f"{before}.key" in listing
    assert f"{after}.key" in listing
    assert secrets(stack, "read", *stored) == "fourth-planted-value-3304"
    set_current(stack, after)
    rotate(stack, "--confirm")
    assert secrets(stack, "read", *stored) == "fourth-planted-value-3304"
