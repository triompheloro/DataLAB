# SPDX-License-Identifier: AGPL-3.0-or-later
"""Applying the migrations of the metadata database.

Migrations run at the start of the API service when `DL_DATABASE_MIGRATE=auto`, or by the
command `python -m datalab_api.db migrate`. Either way they run under a PostgreSQL advisory lock,
so two processes starting together apply each migration once.
"""

from functools import cache
from pathlib import Path
from typing import Final

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from datalab_common.logs import get_logger
from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncEngine

MIGRATIONS: Final = Path(__file__).with_name("migrations")
# An arbitrary constant naming DataLab's migration lock among the server's advisory locks.
LOCK_KEY: Final = 0x44_61_74_61_4C_61_62  # "DataLab"

log = get_logger(__name__)


def _config(connection: Connection | None = None) -> Config:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS))
    config.attributes["connection"] = connection
    return config


@cache
def head() -> str:
    """The latest revision, read once: probes of `/readyz` ask for it every few seconds."""
    revision = ScriptDirectory.from_config(_config()).get_current_head()
    if revision is None:
        raise RuntimeError("no migration exists")
    return revision


def _current(connection: Connection) -> str | None:
    return MigrationContext.configure(connection).get_current_revision()


def _upgrade(connection: Connection) -> tuple[str | None, str]:
    # A session-level lock, held across the transactions Alembic opens for each migration.
    connection.execute(text("SELECT pg_advisory_lock(:key)"), {"key": LOCK_KEY})
    connection.commit()
    try:
        before = _current(connection)
        connection.commit()
        command.upgrade(_config(connection), "head")
        return before, head()
    finally:
        connection.rollback()
        connection.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": LOCK_KEY})
        connection.commit()


async def upgrade(engine: AsyncEngine) -> None:
    """Apply every pending migration. Running it again changes nothing."""
    async with engine.connect() as connection:
        before, after = await connection.run_sync(_upgrade)
    if before != after:
        log.info("database.migrated", "Migrations applied", from_revision=before, to_revision=after)


async def pending(engine: AsyncEngine) -> bool:
    """True when the database is not at the latest migration."""
    async with engine.connect() as connection:
        return await connection.run_sync(_current) != head()
