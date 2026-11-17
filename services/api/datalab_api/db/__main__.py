# SPDX-License-Identifier: AGPL-3.0-or-later
"""`python -m datalab_api.db migrate` applies pending migrations; `check` exits 1 if any.

Both connect as the migration role (`DL_DATABASE_MIGRATION_USER`, secret
`database_migration_password`), the owner of the schema.
"""

import asyncio
import sys

from datalab_common import config, logs, tls
from datalab_common.database import MIGRATION_CREDENTIAL_FILE, Database, DatabaseSettings

from datalab_api.db import migrate

USAGE = "usage: python -m datalab_api.db migrate|check"


async def _run(action: str, database: Database) -> int:
    try:
        if action == "migrate":
            await migrate.upgrade(database.engine)
            return 0
        return 1 if await migrate.pending(database.engine) else 0
    finally:
        await database.close()


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[1] not in {"migrate", "check"}:
        print(USAGE, file=sys.stderr)
        return 2
    try:
        service = config.load(config.ServiceSettings)
        settings = config.load(DatabaseSettings)
        password = config.read_secret(service.secrets_path, MIGRATION_CREDENTIAL_FILE)
    except (config.ConfigurationError, config.SecretError) as error:
        print(f"invalid configuration: {error}", file=sys.stderr)
        return 2
    logs.configure("api", service.log_level)
    context = tls.client_context(service.secrets_path) if service.internal_tls else None
    database = Database.connect(settings, password, migration=True, tls=context)
    return asyncio.run(_run(argv[1], database))


if __name__ == "__main__":
    sys.exit(main(sys.argv))
