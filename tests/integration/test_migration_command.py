# SPDX-License-Identifier: AGPL-3.0-or-later
"""`python -m datalab_api.db` and the migration machinery's refusals (WP-M1-04)."""

import importlib.util
import secrets
from pathlib import Path

import pytest
from alembic import command
from datalab_api.db import __main__ as cli
from datalab_api.db import migrate
from datalab_common.sql import quote_identifier
from datalab_common.testing_postgres import PostgresServer

VERSIONS = Path(migrate.__file__).with_name("migrations") / "versions"


@pytest.fixture
def configured(postgres: PostgresServer, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    """Environment of a fresh database on the test server."""
    import asyncio

    name = f"cli_{secrets.token_hex(6)}"
    asyncio.run(postgres.execute(f"CREATE DATABASE {quote_identifier(name)}"))
    (tmp_path / "database_password").write_text("unused-with-trust", encoding="utf-8")
    for variable, value in {
        "DL_SECRETS_PATH": str(tmp_path),
        "DL_DATABASE_HOST": postgres.host,
        "DL_DATABASE_PORT": str(postgres.port),
        "DL_DATABASE_NAME": name,
        "DL_DATABASE_USER": "postgres",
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
    assert "database_password" in capsys.readouterr().err


def test_migrations_refuse_to_run_outside_the_migration_module() -> None:
    with pytest.raises(RuntimeError, match=r"only through datalab_api\.db\.migrate"):
        command.upgrade(migrate._config(None), "head")


def test_a_migration_folder_without_migrations_has_no_head(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "versions").mkdir()
    monkeypatch.setattr(migrate, "MIGRATIONS", tmp_path)
    with pytest.raises(RuntimeError, match="no migration"):
        migrate.head()


def test_a_migration_is_never_downgraded() -> None:
    spec = importlib.util.spec_from_file_location(
        "migration_0001", VERSIONS / "0001_identity_and_access.py"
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
