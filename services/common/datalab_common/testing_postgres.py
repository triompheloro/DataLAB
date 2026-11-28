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

# datalab: internal-network — a throwaway test database on 127.0.0.1
import socket
import subprocess
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import pytest
from sqlalchemy import TextClause, text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from datalab_common.database import DRIVER, Database
from datalab_common.sql import quote_identifier

DATABASE: Final = "datalab_test"
SYSTEM_INSTALLS: Final = Path("/usr/lib/postgresql")
SUPERUSER: Final = "postgres"
# The roles of data-model.md, "Conventions for the schema", as in production: migrations run as
# OWNER_ROLE, an ordinary role owning the test schemas and databases; services connect as
# RUNTIME_ROLE, a member of APPLICATION_ROLE. Only the fixtures themselves use the superuser.
APPLICATION_ROLE: Final = "datalab_app"
OWNER_ROLE: Final = "datalab_test_owner"
RUNTIME_ROLE: Final = "datalab_test_runtime"
# The sync service's role (decision 6 of #158): a NOLOGIN group role, as in production, and the
# login role of the tests, its only member.
SYNC_ROLE: Final = "datalab_sync"
SYNC_LOGIN_ROLE: Final = "datalab_test_sync"


@dataclass(frozen=True)
class PostgresServer:
    port: int
    host: str = "127.0.0.1"

    def url(self, database: str = DATABASE, user: str = SUPERUSER) -> str:
        return f"{DRIVER}://{user}@{self.host}:{self.port}/{database}"

    async def _execute(self, statement: TextClause) -> None:
        """Run one statement outside a transaction, as the superuser."""
        engine = create_async_engine(self.url(), isolation_level="AUTOCOMMIT")
        try:
            async with engine.connect() as connection:
                await connection.execute(statement)
        finally:
            await engine.dispose()

    async def create_database(self, name: str) -> None:
        """A database owned by OWNER_ROLE, where the services' role may not create anything."""
        quoted = quote_identifier(name)
        await self._execute(text(f"CREATE DATABASE {quoted} OWNER datalab_test_owner"))
        await self._execute(text(f"REVOKE TEMPORARY ON DATABASE {quoted} FROM PUBLIC"))

    async def create_schema(self, name: str) -> None:
        quoted = quote_identifier(name)
        await self._execute(text(f"CREATE SCHEMA {quoted} AUTHORIZATION datalab_test_owner"))

    async def drop_schema(self, name: str) -> None:
        await self._execute(text(f"DROP SCHEMA {quote_identifier(name)} CASCADE"))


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
        _run(
            folder / "psql",
            "-h",
            server.host,
            "-p",
            str(port),
            "-U",
            SUPERUSER,
            "-d",
            DATABASE,
            "-c",
            "CREATE ROLE datalab_app NOLOGIN",
            "-c",
            "CREATE ROLE datalab_test_runtime LOGIN IN ROLE datalab_app",
            "-c",
            "CREATE ROLE datalab_sync NOLOGIN",
            "-c",
            "CREATE ROLE datalab_test_sync LOGIN IN ROLE datalab_sync",
            "-c",
            "CREATE ROLE datalab_test_owner LOGIN",
            "-c",
            "REVOKE TEMPORARY ON DATABASE datalab_test FROM PUBLIC",
        )
        yield server
    finally:
        _run(folder / "pg_ctl", "-D", data, "-m", "immediate", "-w", "stop")


class ScratchDatabase(Database):
    """A database on a schema of its own, connected as its owner (who applies migrations)."""

    def __init__(self, server: PostgresServer, schema: str) -> None:
        super().__init__(self._engine(server, schema, OWNER_ROLE))
        self.server = server
        self.schema = schema
        self._runtime: Database | None = None
        self._sync: Database | None = None

    @staticmethod
    def _engine(server: PostgresServer, schema: str, user: str) -> AsyncEngine:
        return create_async_engine(
            server.url(user=user), connect_args={"server_settings": {"search_path": schema}}
        )

    def runtime(self) -> Database:
        """The same schema as the services' role sees it: rows, never the schema itself."""
        if self._runtime is None:
            self._runtime = Database(self._engine(self.server, self.schema, RUNTIME_ROLE))
        return self._runtime

    def sync(self) -> Database:
        """The same schema as the sync service's role sees it (WP-M1-37)."""
        if self._sync is None:
            self._sync = Database(self._engine(self.server, self.schema, SYNC_LOGIN_ROLE))
        return self._sync

    async def close(self) -> None:
        if self._runtime is not None:
            await self._runtime.close()
        if self._sync is not None:
            await self._sync.close()
        await super().close()


DatabaseFactory = Callable[[], Awaitable[ScratchDatabase]]


@pytest.fixture
async def database_factory(postgres: PostgresServer) -> AsyncIterator[DatabaseFactory]:
    """Make databases, each on a new empty schema of the test database; removed afterwards."""
    made: list[ScratchDatabase] = []

    async def make() -> ScratchDatabase:
        schema = f"test_{secrets.token_hex(8)}"
        await postgres.create_schema(schema)
        database = ScratchDatabase(postgres, schema)
        made.append(database)
        return database

    yield make
    for database in made:
        await database.close()
        await postgres.drop_schema(database.schema)


@pytest.fixture
async def database(database_factory: DatabaseFactory) -> ScratchDatabase:
    """A database on an empty schema of its own."""
    return await database_factory()
