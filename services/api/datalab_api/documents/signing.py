# SPDX-License-Identifier: AGPL-3.0-or-later
"""The keys that sign document tokens, and the keys the sync service verifies them with
(#158, decision 1).

The API service holds the private key (`auth.signed`). The sync service holds none: the API
service writes the public keys it accepts to `token_key`, at start and after a rotation, and
deletes the ones it no longer accepts.
"""

import asyncio
from dataclasses import dataclass
from pathlib import Path

from datalab_common.database import Database
from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert as upsert

from datalab_api.auth import service as auth
from datalab_api.db.tables import token_key


@dataclass
class Signing:
    """The signing keys of the running service, read again from the secrets volume while it
    runs, so that a rotation needs no restart."""

    keys: auth.signed.SigningKeys | None
    # `https://<DL_HOSTNAME>`; without a host name nothing can sign in, and no token is issued.
    issuer: str | None
    # The secrets volume; None when the keys were given and are never read again.
    path: Path | None = None

    async def load(self) -> bool:
        """Read the keys when none was given: the service does not start without a usable key
        (SigningKeyError). Whether there are keys to publish."""
        if self.keys is None and self.path is not None:
            self.keys = await asyncio.to_thread(auth.signed.SigningKeys.load, self.path)
        return self.keys is not None

    async def reload(self) -> bool:
        """Read the keys again; whether the accepted ones changed. An unreadable file keeps the
        keys in use (SigningKeyError is raised for the caller to log)."""
        if self.path is None or self.keys is None:
            return False
        found = await asyncio.to_thread(auth.signed.SigningKeys.load, self.path)
        changed = set(found.accepted) != set(self.keys.accepted)
        self.keys = found
        return changed


async def publish_keys(database: Database, keys: auth.signed.SigningKeys) -> None:
    """Write the public keys `keys` accepts to `token_key`, and delete the others."""
    async with database.transaction() as connection:
        await connection.execute(
            delete(token_key).where(token_key.c.kid.not_in(list(keys.accepted)))
        )
        for kid, public in keys.accepted.items():
            await connection.execute(
                upsert(token_key)
                .values(kid=kid, public_key=public.public_bytes_raw())
                .on_conflict_do_nothing(index_elements=["kid"])
            )
