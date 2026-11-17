# SPDX-License-Identifier: AGPL-3.0-or-later
"""`python -m datalab_api.db` and the migration machinery's refusals (WP-M1-04)."""

import importlib.util
import secrets
from pathlib import Path

import pytest
from alembic import command
from datalab_api.db import __main__ as cli
from datalab_api.db import migrate
from datalab_common.testing_postgres import OWNER_ROLE, PostgresServer

VERSIONS = Path(migrate.__file__).with_name("migrations") / "versions"


@pytest.fixture
def configured(postgres: PostgresServer, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    """Environment of a fresh database on the test server."""
    import asyncio

    name = f"cli_{secrets.token_hex(6)}"
    asyncio.run(postgres.create_database(name))
    (tmp_path / "database_migration_password").write_text("unused-with-trust", encoding="utf-8")
    for variable, value in {
        "DL_SECRETS_PATH": str(tmp_path),
        "DL_INTERNAL_TLS": "off",
        "DL_DATABASE_HOST": postgres.host,
        "DL_DATABASE_PORT": str(postgres.port),
        "DL_DATABASE_NAME": name,
        "DL_DATABASE_MIGRATION_USER": OWNER_ROLE,
    }.items():
        monkeypatch.setenv(variable, value)
    return name


def test_check_reports_pending_migrations_until_migrate_applies_them(configured: str) -> None:
    assert cli.main(["db", "check"]) == 1
    assert cli.main(["db", "migrate"]) == 0
    assert cli.main(["db", "check"]) == 0
    assert cli.main(["db", "migrate"]) == 0


@pytest.mark.parametrize("arguments", [["db"], ["db", "downgrade"], ["db", "migrate", "x"]])
def test_an_unknown_action_prints_the_usage(
    arguments: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(arguments) == 2
    assert "usage" in capsys.readouterr().err


def test_a_missing_password_is_a_configuration_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("DL_SECRETS_PATH", str(tmp_path))
    assert cli.main(["db", "migrate"]) == 2
    assert "database_migration_password" in capsys.readouterr().err


def test_migrations_refuse_to_run_outside_the_migration_module() -> None:
    with pytest.raises(RuntimeError, match=r"only through datalab_api\.db\.migrate"):
        command.upgrade(migrate._config(None), "head")


def test_a_migration_folder_without_migrations_has_no_head(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "versions").mkdir()
    monkeypatch.setattr(migrate, "MIGRATIONS", tmp_path)
    migrate.head.cache_clear()
    try:
        with pytest.raises(RuntimeError, match="no migration"):
            migrate.head()
    finally:
        migrate.head.cache_clear()


@pytest.mark.parametrize("migration", sorted(path.name for path in VERSIONS.glob("0*.py")))
def test_a_migration_is_never_downgraded(migration: str) -> None:
    spec = importlib.util.spec_from_file_location(
        migration.removesuffix(".py"), VERSIONS / migration
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with pytest.raises(NotImplementedError, match="restore from backup"):
        module.downgrade()


def test_running_the_module_exits_with_the_status_of_main(
    configured: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    import runpy

    monkeypatch.setattr("sys.argv", ["datalab_api.db", "check"])
    with pytest.raises(SystemExit) as exited:
        runpy.run_path(cli.__file__, run_name="__main__")
    assert exited.value.code == 1


def test_two_processes_migrating_together_apply_each_migration_once(
    configured: str, postgres: PostgresServer
) -> None:
    """Two services starting at once: the advisory lock makes one wait for the other."""
    import asyncio
    import os
    import subprocess
    import sys

    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    command = [sys.executable, "-m", "datalab_api.db", "migrate"]
    processes = [
        subprocess.Popen(command, env=dict(os.environ), stdout=subprocess.PIPE, text=True)  # noqa: S603 - fixed arguments
        for _ in range(2)
    ]
    # A lock that is never released fails here, instead of hanging until the job's timeout.
    codes = [process.wait(timeout=60) for process in processes]
    assert codes == [0, 0]

    async def versions() -> list[str]:
        engine = create_async_engine(postgres.url(configured))
        try:
            async with engine.connect() as connection:
                rows = await connection.execute(text("SELECT version_num FROM alembic_version"))
                return list(rows.scalars())
        finally:
            await engine.dispose()

    assert asyncio.run(versions()) == [migrate.head()]


@pytest.mark.req("NFR-SEC-002")
def test_rewrap_runs_as_the_services_role_with_the_master_keys(
    configured: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from datalab_common.testing import write_master_key

    assert cli.main(["db", "migrate"]) == 0
    # The services' role needs its own password and the master keys, which migrate does not.
    expect = ["db", "rewrap", "--expect", "a" * 32]
    assert cli.main(["db", "rewrap"]) == 2  # the expected key must be named
    assert cli.main(expect) == 2
    assert "database_password" in capsys.readouterr().err
    (tmp_path / "database_password").write_text("unused-with-trust", encoding="utf-8")
    assert cli.main(expect) == 2
    assert "no master key" in capsys.readouterr().err
    write_master_key(tmp_path)
    monkeypatch.setenv("DL_DATABASE_USER", "datalab_test_runtime")
    assert cli.main(expect) == 0
    # A rotation that expects another current key stops instead of re-wrapping.
    assert cli.main(["db", "rewrap", "--expect", "b" * 32]) == 3
    assert "the current master key is not" in capsys.readouterr().err
    # A data key left under another master key fails the command (it cannot be confirmed).

    async def one_left(connection: object, master_key_id: str) -> int:
        return 1

    monkeypatch.setattr("datalab_api.db.encryption.count_not_under", one_left)
    assert cli.main(expect) == 4
    assert "still under another master key" in capsys.readouterr().err
