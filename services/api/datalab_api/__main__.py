# SPDX-License-Identifier: AGPL-3.0-or-later
"""Start the API service: `python -m datalab_api`."""

import asyncio
import sys

from datalab_common import config, logs, server
from datalab_common.database import CREDENTIAL_FILE, Database, DatabaseSettings

from datalab_api.app import SERVICE, build
from datalab_api.db import migrate
from datalab_api.settings import ApiSettings

log = logs.get_logger(__name__)


def _refuse(problems: list[str]) -> int:
    # Logging is not configured yet: the level is part of what failed.
    print(f"DataLab {SERVICE} cannot start: invalid configuration", file=sys.stderr)
    for problem in problems:
        print(f"  {problem}", file=sys.stderr)
    return 2


async def _run(
    settings: ApiSettings, database_settings: DatabaseSettings, database: Database
) -> int:
    try:
        if database_settings.migrate == "auto":
            try:
                await migrate.upgrade(database.engine)
            except Exception as error:  # the service cannot run on an unknown schema
                log.error(
                    "database.migration_failed", "Migrations could not be applied", error=error
                )
                return 1
        try:
            app = build(settings, database)
        except OSError as error:
            log.error("service.start_failed", "The storage volume cannot be prepared", error=error)
            return 1
        await server.serve(app, settings)
        return 0
    finally:
        await database.close()


def main() -> int:
    problems: list[str] = []
    try:
        settings = config.load(ApiSettings)
    except config.ConfigurationError as error:
        problems += error.problems
    try:
        database_settings = config.load(DatabaseSettings)
    except config.ConfigurationError as error:
        problems += error.problems
    if problems:
        return _refuse(problems)
    try:
        password = config.read_secret(settings.secrets_path, CREDENTIAL_FILE)
    except config.SecretError as error:
        return _refuse([str(error)])
    logs.configure(SERVICE, settings.log_level)
    database = Database.connect(database_settings, password)
    return asyncio.run(_run(settings, database_settings, database))


if __name__ == "__main__":
    sys.exit(main())
