# SPDX-License-Identifier: AGPL-3.0-or-later
"""Database commands run by the operator tool:

- `python -m datalab_api.db migrate` applies pending migrations; `check` exits 1 if any. Both
  connect as the migration role (`DL_DATABASE_MIGRATION_USER`, secret
  `database_migration_password`), the owner of the schema.
- `python -m datalab_api.db rewrap --expect <id>` re-wraps every data key under the current master
  key, in one transaction (`datalab rotate-key master`). It refuses (exit 3) when the current key
  is not `<id>`, and fails (exit 4) when a data key is left under another key. It connects as
  the services' role and reads the master keys of the secrets volume.
"""

import asyncio
import sys
from typing import Final, cast

from datalab_common import config, envelope, logs, tls
from datalab_common.database import (
    CREDENTIAL_FILE,
    MIGRATION_CREDENTIAL_FILE,
    Database,
    DatabaseSettings,
)

from datalab_api.db import encryption, migrate

USAGE: Final = "usage: python -m datalab_api.db migrate|check|rewrap --expect <master key id>"
ACTIONS: Final = ("migrate", "check", "rewrap")

log = logs.get_logger(__name__)


async def _run(
    action: str, database: Database, masters: envelope.MasterKeys | None, expected: str = ""
) -> int:
    try:
        if action == "migrate":
            await migrate.upgrade(database.engine)
            return 0
        if action == "check":
            return 1 if await migrate.pending(database.engine) else 0
        loaded = cast("envelope.MasterKeys", masters)  # main() loads them for this action
        if loaded.current.id != expected:
            print(f"the current master key is not {expected}", file=sys.stderr)
            return 3
        async with database.transaction() as connection:
            changed = await encryption.rewrap_all(connection, loaded)
            left = await encryption.count_not_under(connection, loaded.current.id)
        if left:
            print(f"{left} data keys are still under another master key", file=sys.stderr)
            return 4
        log.info(
            "keys.rewrapped",
            "Data keys re-wrapped",
            key_count=changed,
            master_key_id=loaded.current.id,
        )
        return 0
    finally:
        await database.close()


def main(argv: list[str]) -> int:
    rewrap = len(argv) == 4 and argv[1] == "rewrap" and argv[2] == "--expect"
    if not (rewrap or (len(argv) == 2 and argv[1] in {"migrate", "check"})):
        print(USAGE, file=sys.stderr)
        return 2
    action = argv[1]
    expected = argv[3] if rewrap else ""
    masters = None
    try:
        service = config.load(config.ServiceSettings)
        settings = config.load(DatabaseSettings)
        owner = action in {"migrate", "check"}
        password = config.read_secret(
            service.secrets_path, MIGRATION_CREDENTIAL_FILE if owner else CREDENTIAL_FILE
        )
        if not owner:
            masters = envelope.MasterKeys.load(service.secrets_path / envelope.MASTER_FOLDER)
    except (config.ConfigurationError, config.SecretError, envelope.MasterKeyError) as error:
        print(f"invalid configuration: {error}", file=sys.stderr)
        return 2
    logs.configure("api", service.log_level)
    context = tls.client_context(service.secrets_path) if service.internal_tls else None
    database = Database.connect(settings, password, migration=owner, tls=context)
    return asyncio.run(_run(action, database, masters, expected))


if __name__ == "__main__":
    sys.exit(main(sys.argv))
