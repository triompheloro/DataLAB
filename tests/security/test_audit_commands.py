# SPDX-License-Identifier: AGPL-3.0-or-later
"""The audit commands of the operator tool (WP-M1-10): verify, checkpoint, key rotation."""

import asyncio
import json
import os
import runpy
import secrets
from pathlib import Path

import pytest
from datalab_api.audit import __main__ as cli
from datalab_api.db import __main__ as database_cli
from datalab_common.testing_postgres import OWNER_ROLE, RUNTIME_ROLE, PostgresServer
from datalab_common.testing_stack import Stack
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

pytestmark = [pytest.mark.req("FR-WS-052"), pytest.mark.req("T-STO-03")]


@pytest.fixture
def configured(postgres: PostgresServer, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    """A migrated database, and the API's secrets: its password and the audit key."""
    name = f"audit_{secrets.token_hex(6)}"
    asyncio.run(postgres.create_database(name))
    for secret in ("database_password", "database_migration_password"):
        (tmp_path / secret).write_text("unused-with-trust", encoding="utf-8")
    (tmp_path / "keys").mkdir()
    key = tmp_path / "keys" / "audit_checkpoint.key"
    key.write_bytes(os.urandom(32))
    key.chmod(0o400)
    for variable, value in {
        "DL_SECRETS_PATH": str(tmp_path),
        "DL_INTERNAL_TLS": "off",
        "DL_AUDIT_ANCHOR_PATH": str(tmp_path),
        "DL_DATABASE_HOST": postgres.host,
        "DL_DATABASE_PORT": str(postgres.port),
        "DL_DATABASE_NAME": name,
        "DL_DATABASE_USER": RUNTIME_ROLE,
        "DL_DATABASE_MIGRATION_USER": OWNER_ROLE,
    }.items():
        monkeypatch.setenv(variable, value)
    assert database_cli.main(["db", "migrate"]) == 0
    return name


def events(postgres: PostgresServer, database: str) -> list[tuple[str, str, dict[str, object]]]:
    async def read() -> list[tuple[str, str, dict[str, object]]]:
        engine = create_async_engine(postgres.url(database))
        try:
            async with engine.connect() as connection:
                rows = await connection.execute(
                    text("SELECT event, outcome, details FROM audit_event ORDER BY seq")
                )
                return [(row[0], row[1], row[2]) for row in rows]
        finally:
            await engine.dispose()

    return asyncio.run(read())


def test_a_rotation_is_recorded_with_a_checkpoint_and_the_log_verifies(
    configured: str, postgres: PostgresServer, capsys: pytest.CaptureFixture[str]
) -> None:
    key_id = "c" * 32
    assert cli.main(["audit", "rotated", "master", key_id, "rewrapped"]) == 0
    assert "Audit checkpoint at entry 1" in capsys.readouterr().out
    assert cli.main(["audit", "checkpoint"]) == 0
    assert cli.main(["audit", "verify"]) == 0
    assert "Audit log: intact, 1 entries, 1 checkpoints" in capsys.readouterr().out
    recorded = events(postgres, configured)
    assert recorded[0] == (
        "key.rotated",
        "success",
        {"key": "master", "key_id": "cccccccc-cccc-cccc-cccc-cccccccccccc", "step": "rewrapped"},
    )
    assert recorded[1] == ("audit.verified", "success", {"entry_count": 1, "checkpoint_count": 1})


def test_a_broken_log_fails_the_verification_and_is_recorded(
    configured: str, postgres: PostgresServer, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["audit", "rotated", "master", "c" * 32, "rewrapped"]) == 0
    assert cli.main(["audit", "rotated", "master", "c" * 32, "confirmed"]) == 0

    async def tamper() -> None:
        engine = create_async_engine(postgres.url(configured))
        try:
            async with engine.begin() as connection:
                await connection.execute(
                    text("UPDATE audit_event SET outcome = 'error' WHERE seq = 1")
                )
        finally:
            await engine.dispose()

    asyncio.run(tamper())
    assert cli.main(["audit", "verify"]) == 1
    assert "NOT INTACT" in capsys.readouterr().out
    assert events(postgres, configured)[-1] == (
        "audit.verified",
        "error",
        {"entry_count": 0, "checkpoint_count": 2, "first_broken_seq": 1},
    )


@pytest.mark.parametrize(
    "arguments",
    [
        [],
        ["verify", "x"],
        ["rotated", "master", "short", "rewrapped"],
        ["rotated", "signing", "c" * 32, "rewrapped"],
        ["rotated", "master", "c" * 32, "begun"],
    ],
)
def test_unknown_commands_print_the_usage(
    arguments: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["audit", *arguments]) == 2
    assert "usage" in capsys.readouterr().err


def test_a_missing_audit_key_is_a_configuration_error(
    configured: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("DL_SECRETS_PATH", str(tmp_path / "elsewhere"))
    assert cli.main(["audit", "verify"]) == 2
    assert "invalid configuration" in capsys.readouterr().err


def test_running_the_module_exits_with_the_status_of_main(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("sys.argv", ["datalab_api.audit"])
    with pytest.raises(SystemExit) as exited:
        runpy.run_path(cli.__file__, run_name="__main__")
    assert exited.value.code == 2


def test_doctor_verifies_the_audit_log_of_an_installation(stack: Stack) -> None:
    rotated = stack.tool("rotate-key", "master", check=False)
    assert rotated.returncode == 0, rotated.stdout + rotated.stderr
    assert stack.tool("rotate-key", "master", "--confirm", check=False).returncode == 0
    checked = stack.tool("doctor", "--verify-audit", check=False)
    assert "Audit log: intact" in checked.stdout, checked.stdout + checked.stderr
    reanchored = stack.tool("doctor", "--re-anchor", "--verify-audit", check=False)
    assert "re-anchored at its last entry; it was intact" in reanchored.stdout, reanchored.stdout
    assert "Audit log: intact" in reanchored.stdout, reanchored.stdout
    listing = stack.compose(
        "exec",
        "-T",
        "api",
        "python",
        "-c",
        "import asyncio, json\n"
        "from datalab_common import config, tls\n"
        "from datalab_common.database import CREDENTIAL_FILE, Database, DatabaseSettings\n"
        "from sqlalchemy import text\n"
        "async def main():\n"
        "    s = config.load(config.ServiceSettings)\n"
        "    d = Database.connect(config.load(DatabaseSettings),\n"
        "        config.read_secret(s.secrets_path, CREDENTIAL_FILE),\n"
        "        tls=tls.client_context(s.secrets_path))\n"
        "    async with d.transaction() as c:\n"
        "        query = text('SELECT event, details FROM audit_event ORDER BY seq')\n"
        "        rows = await c.execute(query)\n"
        "        print(json.dumps([[r[0], r[1]] for r in rows]))\n"
        "    await d.close()\n"
        "asyncio.run(main())\n",
    ).stdout
    recorded = json.loads(listing)
    steps = [details["step"] for event, details in recorded if event == "key.rotated"]
    assert steps[-2:] == ["rewrapped", "confirmed"]
    assert [event for event, _ in recorded[-3:]] == [
        "audit.verified",
        "audit.reanchored",
        "audit.verified",
    ]


def test_a_checkpoint_after_tampering_is_refused(
    configured: str, postgres: PostgresServer, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["audit", "rotated", "master", "c" * 32, "rewrapped"]) == 0

    async def tamper() -> None:
        engine = create_async_engine(postgres.url(configured))
        try:
            async with engine.begin() as connection:
                await connection.execute(text("DELETE FROM audit_checkpoint"))
                await connection.execute(text("UPDATE audit_event SET hash = prev_hash"))
        finally:
            await engine.dispose()

    asyncio.run(tamper())
    capsys.readouterr()
    assert cli.main(["audit", "checkpoint"]) == 1
    assert "Audit checkpoint refused" in capsys.readouterr().err
    assert events(postgres, configured)[-1][:2] == ("audit.verified", "error")
    # A rotation is still recorded and still succeeds: breaking the chain blocks no rotation.
    assert cli.main(["audit", "rotated", "master", "c" * 32, "confirmed"]) == 0
    assert "Audit checkpoint refused" in capsys.readouterr().err
    assert [event for event, _, _ in events(postgres, configured)].count("key.rotated") == 2
    # After the investigation, the operator re-anchors, and checkpoints resume.
    assert cli.main(["audit", "reanchor"]) == 0
    assert "re-anchored at its last entry; it was NOT INTACT" in capsys.readouterr().out
    assert cli.main(["audit", "checkpoint"]) == 0
