# SPDX-License-Identifier: AGPL-3.0-or-later
from pathlib import Path

import pytest
from datalab_common import config
from datalab_common.config import SecretValue
from datalab_common.database import Database, DatabaseSettings, url
from sqlalchemy.ext.asyncio import create_async_engine

PLANTED = "Planted-Password-3371"


@pytest.mark.req("NFR-OPS-003")
def test_database_settings_have_documented_defaults() -> None:
    settings = config.load(DatabaseSettings, {})
    assert (settings.host, settings.port, settings.name, settings.user) == (
        "postgres",
        5432,
        "datalab",
        "datalab",
    )
    assert (settings.pool_size, settings.pool_max_overflow, settings.migrate) == (10, 10, "auto")


@pytest.mark.parametrize(
    ("variable", "raw"),
    [
        ("DL_DATABASE_POOL_SIZE", "0"),
        ("DL_DATABASE_POOL_SIZE", "x"),
        ("DL_DATABASE_POOL_MAX_OVERFLOW", "-1"),
        ("DL_DATABASE_MIGRATE", "always"),
        ("DL_DATABASE_PORT", "70000"),
    ],
)
def test_invalid_database_settings_are_refused(variable: str, raw: str) -> None:
    with pytest.raises(config.ConfigurationError, match=variable):
        config.load(DatabaseSettings, {variable: raw})


def test_the_password_never_prints_with_the_address() -> None:
    address = url(config.load(DatabaseSettings, {}), SecretValue(PLANTED))
    assert PLANTED not in str(address)
    assert PLANTED not in repr(address)
    assert address.password == PLANTED


@pytest.mark.anyio
async def test_a_pool_is_created_without_connecting() -> None:
    database = Database.connect(config.load(DatabaseSettings, {}), SecretValue(PLANTED))
    assert database.engine.pool.size() == 10  # type: ignore[attr-defined]  # a QueuePool
    await database.close()


@pytest.mark.anyio
async def test_an_unreachable_server_is_reported_not_raised() -> None:
    database = Database(create_async_engine("postgresql+asyncpg://datalab@127.0.0.1:1/datalab"))
    assert not await database.reachable()
    await database.close()


def test_test_servers_are_found_from_the_variable_then_path_then_the_system(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from datalab_common import testing_postgres

    monkeypatch.setenv("DL_TEST_POSTGRES_BIN", str(tmp_path))
    assert testing_postgres.binaries() == tmp_path
    monkeypatch.delenv("DL_TEST_POSTGRES_BIN")
    monkeypatch.setattr("shutil.which", lambda name: str(tmp_path / name))
    assert testing_postgres.binaries() == tmp_path
    monkeypatch.setattr("shutil.which", lambda name: None)
    for version in ("9", "16", "18"):
        (tmp_path / version / "bin").mkdir(parents=True)
    monkeypatch.setattr(testing_postgres, "SYSTEM_INSTALLS", tmp_path)
    assert testing_postgres.binaries() == tmp_path / "18" / "bin"
    monkeypatch.setattr(testing_postgres, "SYSTEM_INSTALLS", tmp_path / "none")
    with pytest.raises(pytest.fail.Exception, match="PostgreSQL server binaries not found"):
        testing_postgres.binaries()
