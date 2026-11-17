# SPDX-License-Identifier: AGPL-3.0-or-later
"""Access to the metadata database (ADR-0005): engine, pool and transactions.

Every request that touches the database runs in one transaction, opened by `transaction()` and
committed when the block ends without an exception, rolled back otherwise. Queries are SQLAlchemy
expressions or `text()` with bound parameters; values are never placed in SQL text (NFR-SEC-008).
"""

import dataclasses
import ssl
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Final

from sqlalchemy import URL, text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from datalab_common.config import InvalidValueError, SecretValue, env, port

DRIVER: Final = "postgresql+asyncpg"
CREDENTIAL_FILE: Final = "database_password"
MIGRATION_CREDENTIAL_FILE: Final = "database_migration_password"


def _positive(raw: str) -> int:
    if not (raw.isascii() and raw.isdigit()) or int(raw) < 1:
        raise InvalidValueError("must be a whole number of at least 1")
    return int(raw)


def _count(raw: str) -> int:
    if not (raw.isascii() and raw.isdigit()):
        raise InvalidValueError("must be a whole number of at least 0")
    return int(raw)


def _migrate(raw: str) -> str:
    if raw not in {"auto", "off"}:
        raise InvalidValueError("must be auto or off")
    return raw


@dataclasses.dataclass(frozen=True, slots=True)
class DatabaseSettings:
    host: str = dataclasses.field(
        metadata=env(
            "DL_DATABASE_HOST",
            parse=str,
            default="postgres",
            doc="Host name of the PostgreSQL server",
        )
    )
    port: int = dataclasses.field(
        metadata=env(
            "DL_DATABASE_PORT", parse=port, default="5432", doc="Port of the PostgreSQL server"
        )
    )
    name: str = dataclasses.field(
        metadata=env(
            "DL_DATABASE_NAME",
            parse=str,
            default="datalab",
            doc="Database holding DataLab's metadata (never the identity server's)",
        )
    )
    user: str = dataclasses.field(
        metadata=env(
            "DL_DATABASE_USER",
            parse=str,
            default="datalab",
            doc="Role the services connect as, a member of datalab_app that cannot change the "
            "schema; its password is the secret database_password",
        )
    )
    migration_user: str = dataclasses.field(
        metadata=env(
            "DL_DATABASE_MIGRATION_USER",
            parse=str,
            default="datalab_owner",
            doc="Role owning the schema, used only to apply migrations; its password is the "
            "secret database_migration_password",
        )
    )
    pool_size: int = dataclasses.field(
        metadata=env(
            "DL_DATABASE_POOL_SIZE",
            parse=_positive,
            default="10",
            doc="Connections each service process keeps open",
        )
    )
    pool_max_overflow: int = dataclasses.field(
        metadata=env(
            "DL_DATABASE_POOL_MAX_OVERFLOW",
            parse=_count,
            default="10",
            doc="Extra connections opened under load, closed when idle",
        )
    )
    migrate: str = dataclasses.field(
        metadata=env(
            "DL_DATABASE_MIGRATE",
            parse=_migrate,
            default="auto",
            doc="auto: the API service applies pending migrations at start; off: an "
            "operator runs them, and the service is not ready until they are applied",
        )
    )


def url(settings: DatabaseSettings, password: SecretValue, *, user: str | None = None) -> URL:
    # A URL object prints with its password masked.
    return URL.create(
        DRIVER,
        username=user or settings.user,
        password=password.reveal(),
        host=settings.host,
        port=settings.port,
        database=settings.name,
    )


class Database:
    def __init__(self, engine: AsyncEngine) -> None:
        self.engine = engine

    @classmethod
    def connect(
        cls,
        settings: DatabaseSettings,
        password: SecretValue,
        *,
        migration: bool = False,
        tls: ssl.SSLContext | None = None,
    ) -> Database:
        """Create the pool, as the services' role or, with `migration`, as the migration role,
        over TLS when a context is given (NFR-SEC-001). Connections are opened when first
        needed."""
        engine = create_async_engine(
            url(settings, password, user=settings.migration_user if migration else None),
            connect_args={"ssl": tls} if tls is not None else {},
            pool_size=settings.pool_size,
            max_overflow=settings.pool_max_overflow,
            pool_pre_ping=True,
            # Statements are never logged: they could hold literal values.
            echo=False,
        )
        return cls(engine)

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[AsyncConnection]:
        """One transaction: committed at the end of the block, rolled back on an exception."""
        async with self.engine.begin() as connection:
            yield connection

    async def reachable(self) -> bool:
        try:
            async with self.engine.connect() as connection:
                await connection.execute(text("SELECT 1"))
        except Exception:  # any failure to reach the server means not reachable
            return False
        return True

    async def close(self) -> None:
        await self.engine.dispose()
