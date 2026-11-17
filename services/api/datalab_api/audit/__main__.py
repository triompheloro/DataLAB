# SPDX-License-Identifier: AGPL-3.0-or-later
"""Audit commands run by the operator tool, in the API image, as the services' role:

- `python -m datalab_api.audit verify` recomputes the chain and checks the checkpoints, records
  `audit.verified`, and exits 1 when the log is not intact (`datalab doctor --verify-audit`);
- `python -m datalab_api.audit checkpoint` records a checkpoint of the last entry, and exits 1
  when it is refused because the log changed since the anchor;
- `python -m datalab_api.audit reanchor`, after the operator has investigated a refusal, records
  `audit.reanchored` and checkpoints the current head (`datalab doctor --re-anchor`);
- `python -m datalab_api.audit rotated <key> <key id> <step>` records `key.rotated` and a
  checkpoint, as every key rotation does (secrets-and-crypto.md, "Rotation"; audit.md); a refused
  checkpoint is reported but does not fail the rotation.
"""

import asyncio
import re
import sys
import uuid
from typing import Final

from datalab_common import config, logs, tls
from datalab_common.database import CREDENTIAL_FILE, Database, DatabaseSettings

from datalab_api.audit import service
from datalab_api.audit.schemas import Actor, AuditError, Auth, Entry
from datalab_api.settings import ApiSettings

USAGE: Final = (
    "usage: python -m datalab_api.audit verify|checkpoint|reanchor|rotated <key> <key id> <step>"
)
KEY_FILE: Final = "keys/audit_checkpoint.key"
KEYS: Final = ("master",)
STEPS: Final = ("rewrapped", "confirmed")
KEY_ID = re.compile(r"[0-9a-f]{32}")


def _rotation(arguments: list[str]) -> Entry | None:
    if len(arguments) != 3 or arguments[0] not in KEYS or arguments[2] not in STEPS:
        return None
    if not KEY_ID.fullmatch(arguments[1]):
        return None
    return Entry(
        event="key.rotated",
        actor=Actor.operator(),
        auth=Auth.service(),
        details={"key": arguments[0], "key_id": uuid.UUID(arguments[1]), "step": arguments[2]},
    )


async def _verify(database: Database, key: service.CheckpointKey, anchor: service.Anchor) -> int:
    async with database.transaction() as connection:
        result = await service.verify_and_record(
            connection, key, anchor, Actor.operator(), Auth.service()
        )
    print(
        f"Audit log: {'intact' if result.intact else 'NOT INTACT'}, "
        f"{result.checked} entries, {result.checkpoints} checkpoints"
        + (f"; {result.reason}" if result.reason else "")
    )
    return 0 if result.intact else 1


async def _run(
    action: str,
    database: Database,
    key: service.CheckpointKey,
    anchor: service.Anchor,
    rotation: Entry | None,
) -> int:
    try:
        if action == "verify":
            return await _verify(database, key, anchor)
        if action == "reanchor":
            result = await service.reanchor(database, key, anchor, Actor.operator())
            print(
                f"Audit log re-anchored at its last entry; it was "
                f"{'intact' if result.intact else 'NOT INTACT'}"
                + (f": {result.reason}" if result.reason else "")
            )
            return 0
        if rotation is not None:
            async with database.transaction() as connection:
                await service.record(connection, rotation)
        try:
            seq = await service.checkpointed(database, key, anchor, Actor.operator())
        except service.ChainBrokenError as error:
            print(
                f"Audit checkpoint refused: {error}; run datalab doctor --verify-audit",
                file=sys.stderr,
            )
            # A rotation is recorded even so: an attacker who breaks the chain must not block
            # the key rotation that answers the incident.
            return 0 if rotation is not None else 1
        print(f"Audit checkpoint at entry {seq}")
        return 0
    finally:
        await database.close()


def main(argv: list[str]) -> int:
    action = argv[1] if len(argv) > 1 else ""
    rotation = _rotation(argv[2:]) if action == "rotated" else None
    valid = (action in {"verify", "checkpoint", "reanchor"} and len(argv) == 2) or (
        rotation is not None
    )
    if not valid:
        print(USAGE, file=sys.stderr)
        return 2
    try:
        settings = config.load(ApiSettings)
        database_settings = config.load(DatabaseSettings)
        password = config.read_secret(settings.secrets_path, CREDENTIAL_FILE)
        key = service.CheckpointKey.load(settings.secrets_path / KEY_FILE)
    except (config.ConfigurationError, config.SecretError, AuditError) as error:
        print(f"invalid configuration: {error}", file=sys.stderr)
        return 2
    logs.configure("api", settings.log_level)
    context = tls.client_context(settings.secrets_path) if settings.internal_tls else None
    database = Database.connect(database_settings, password, tls=context)
    anchor = service.Anchor(settings.audit_anchor_path)
    return asyncio.run(_run(action, database, key, anchor, rotation))


if __name__ == "__main__":
    sys.exit(main(sys.argv))
