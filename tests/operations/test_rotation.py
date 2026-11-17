# SPDX-License-Identifier: AGPL-3.0-or-later
"""`datalab rotate-key master` on an installed stack (WP-M1-09, acceptance criteria 4 and 5)."""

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
from sqlalchemy import insert, select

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
                blob = await sealer.encrypt(envelope.Scope(workspace), "value_enc", record,
                                            config.SecretValue(arguments[0]))
                await connection.execute(insert(tables.secret).values(
                    id=record, workspace_id=workspace, name="s", value_enc=blob))
                print(workspace, record)
            elif action == "read":
                workspace, record = uuid.UUID(arguments[0]), uuid.UUID(arguments[1])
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


def current_master(stack: Stack) -> str:
    return stack.secret("api/keys/master/current").strip()


def test_a_rotation_interrupted_at_every_step_resumes_and_loses_nothing(stack: Stack) -> None:
    first = secrets(stack, "store", "first-planted-value-3301").split()
    before = current_master(stack)
    assert secrets(stack, "masters") == before

    # Interrupted after each step in turn; each run resumes where the previous one stopped.
    for step in ("key-written", "switched", "restarted"):
        rotate(stack, "--stop-after", step)
        assert secrets(stack, "read", *first) == "first-planted-value-3301"
    second = secrets(stack, "store", "second-planted-value-3302").split()
    finished = rotate(stack)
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
        f"mkdir -p /tmp/old && cp /run/secrets/datalab/keys/master/{before}.key {old} "
        f"&& chmod 0400 {old} && echo {before} > /tmp/old/current",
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


def test_confirming_without_a_finished_rotation_is_refused(stack: Stack) -> None:
    result = stack.tool("rotate-key", "master", "--confirm", check=False)
    assert result.returncode == 1
    assert "no finished rotation to confirm" in result.stderr
