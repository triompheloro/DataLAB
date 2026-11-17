# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pytest fixtures giving tests a real PostgreSQL (test-strategy.md, "Isolation").

The test session starts one throwaway cluster from the installed server binaries, listening only
on 127.0.0.1 (a Unix socket path can exceed its 107-byte limit under deep temporary folders), and
creates one database. Each test then gets its own schema in it, through the
`database_factory` fixture, so tests running in parallel never see each other's rows.

The binaries are taken from `DL_TEST_POSTGRES_BIN`, else from PATH, else from the newest
`/usr/lib/postgresql/*/bin`. A missing server fails the tests that need it: they are not skipped.
"""

import os
import secrets
import shutil
import socket
import subprocess
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from datalab_common.database import DRIVER, Database
from datalab_common.sql import quote_identifier

DATABASE: Final = "datalab_test"
SYSTEM_INSTALLS: Final = Path("/usr/lib/postgresql")
SUPERUSER: Final = "postgres"


@dataclass(frozen=True)
class PostgresServer:
    port: int
    host: str = "127.0.0.1"

    def url(self, database: str = DATABASE) -> str:
        return f"{DRIVER}://{SUPERUSER}@{self.host}:{self.port}/{database}"

    async def execute(self, statement: str, database: str = DATABASE) -> None:
        """Run one statement outside a transaction (schemas are created and dropped this way)."""
        engine = create_async_engine(self.url(database), isolation_level="AUTOCOMMIT")
        try:
            async with engine.connect() as connection:
                await connection.execute(text(statement))
        finally:
            await engine.dispose()


def binaries() -> Path:
    if configured := os.environ.get("DL_TEST_POSTGRES_BIN"):
        return Path(configured)
    if found := shutil.which("pg_ctl"):
        return Path(found).parent
    installed = sorted(
        (path for path in SYSTEM_INSTALLS.glob("*/bin") if path.parent.name.isdigit()),
        key=lambda path: int(path.parent.name),
    )
    if not installed:
        pytest.fail(
            "PostgreSQL server binaries not found: install PostgreSQL or set DL_TEST_POSTGRES_BIN"
        )
    return installed[-1]


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
        return port


def _run(*command: str | Path) -> None:
    # The test's own PostgreSQL tools, with fixed arguments.
    subprocess.run([str(part) for part in command], check=True, capture_output=True)  # noqa: S603


@pytest.fixture(scope="session")
def postgres(tmp_path_factory: pytest.TempPathFactory) -> Iterator[PostgresServer]:
    folder = binaries()
    root = tmp_path_factory.mktemp("postgres")
    data = root / "data"
    _run(
        folder / "initdb",
        "-D",
        data,
        "-U",
        SUPERUSER,
        "--auth=trust",
        "-E",
        "UTF8",
        "--no-sync",
        "--no-instructions",
    )
    port = _free_port()
    options = f"-k '' -p {port} -c listen_addresses=127.0.0.1 -c fsync=off"
    _run(folder / "pg_ctl", "-D", data, "-o", options, "-w", "-l", root / "server.log", "start")
    server = PostgresServer(port=port)
    try:
        _run(folder / "createdb", "-h", server.host, "-p", str(port), "-U", SUPERUSER, DATABASE)
        yield server
    finally:
        _run(folder / "pg_ctl", "-D", data, "-m", "immediate", "-w", "stop")


DatabaseFactory = Callable[[], Awaitable[Database]]


@pytest.fixture
async def database_factory(postgres: PostgresServer) -> AsyncIterator[DatabaseFactory]:
    """Make databases, each on a new empty schema of the test database; removed afterwards."""
    made: list[tuple[str, Database]] = []

    async def make() -> Database:
        schema = f"test_{secrets.token_hex(8)}"
        await postgres.execute(f"CREATE SCHEMA {quote_identifier(schema)}")
        engine = create_async_engine(
            postgres.url(), connect_args={"server_settings": {"search_path": schema}}
        )
        database = Database(engine)
        made.append((schema, database))
        return database

    yield make
    for schema, database in made:
        await database.close()
        await postgres.execute(f"DROP SCHEMA {quote_identifier(schema)} CASCADE")


@pytest.fixture
async def database(database_factory: DatabaseFactory) -> Database:
    """A database on an empty schema of its own."""
    return await database_factory()
