# SPDX-License-Identifier: AGPL-3.0-or-later
"""Start the API service: `python -m datalab_api`."""

import asyncio
import sys

from datalab_common import config, envelope, logs, server, tls
from datalab_common.clock import SystemClock
from datalab_common.database import (
    CREDENTIAL_FILE,
    MIGRATION_CREDENTIAL_FILE,
    Database,
    DatabaseSettings,
)

from datalab_api.app import SERVICE, build
from datalab_api.audit import service as audit
from datalab_api.audit.schemas import AuditError
from datalab_api.auth import service as auth_setup
from datalab_api.catalogue import service as catalogue
from datalab_api.db import migrate
from datalab_api.sandbox_api import service as sandbox_api
from datalab_api.settings import ApiSettings

log = logs.get_logger(__name__)
AUDIT_KEY = "keys/audit_checkpoint.key"


def _refuse(problems: list[str]) -> int:
    # Logging is not configured yet: the level is part of what failed.
    print(f"DataLab {SERVICE} cannot start: invalid configuration", file=sys.stderr)
    for problem in problems:
        print(f"  {problem}", file=sys.stderr)
    return 2


async def _migrate(migrator: Database) -> bool:
    """Apply pending migrations as the migration role, then close its connections."""
    try:
        await migrate.upgrade(migrator.engine)
    except Exception as error:  # the service cannot run on an unknown schema
        log.error("database.migration_failed", "Migrations could not be applied", error=error)
        return False
    finally:
        await migrator.close()
    return True


def _launcher(settings: ApiSettings) -> sandbox_api.LauncherClient | None:
    """The client of the launcher; None where the installation has no client certificate for it
    (an installation made before the launcher: no sandbox can be started)."""
    found = tls.files(settings.secrets_path, sandbox_api.CLIENT_FOLDER)
    if not settings.internal_tls or not found.certificate.is_file():
        log.warning("sandbox.no_launcher", "No certificate for the launcher: no sandbox starts")
        return None
    return sandbox_api.LauncherClient.connect(settings.launcher_url, settings.secrets_path)


async def _run(
    settings: ApiSettings,
    database: Database,
    migrator: Database | None,
    audit_key: audit.CheckpointKey,
    client_secret: config.SecretValue | None,
    valkey_password: config.SecretValue,
    masters: envelope.MasterKeys,
    admin_secret: config.SecretValue | None,
) -> int:
    http = auth_setup.http_client(settings) if client_secret is not None else None
    valkey = auth_setup.valkey_client(settings, valkey_password)
    launcher = _launcher(settings)
    try:
        if migrator is not None and not await _migrate(migrator):
            return 1
        clock = SystemClock()
        authentication = (
            auth_setup.authentication(
                settings,
                database,
                clock,
                client_secret,
                http,
                limiter=auth_setup.rate_limiter(valkey, clock),
            )
            if client_secret is not None and http is not None
            else None
        )
        try:
            accounts = (
                auth_setup.BundledAccounts(http, admin_secret)
                if admin_secret is not None and http is not None
                else None
            )
            app = build(
                settings,
                database,
                clock=clock,
                authentication=authentication,
                masters=masters,
                accounts=accounts,
                valkey=valkey,
                launcher=launcher,
            )
        except OSError as error:
            log.error("service.start_failed", "The storage volume cannot be prepared", error=error)
            return 1
        anchor = audit.Anchor(settings.audit_anchor_path)
        checkpoints = asyncio.create_task(audit.daily_checkpoints(database, audit_key, anchor))
        # The recycle bin's purge, until the job queue takes it over (WP-M2-18; #63).
        purges = asyncio.create_task(
            catalogue.purge_periodically(
                database, app.state.object_types, clock, app.state.recycle_bin
            )
        )
        # The sandbox listener, on its own port: only the sandboxes' networks lead to it.
        listener = sandbox_api.listener_server(
            app.state.sandbox_listener, settings.sandbox_port, settings.log_level
        )
        listening = asyncio.create_task(listener.serve())
        try:
            await server.serve(app, settings)
        finally:
            listener.should_exit = True
            await listening
            purges.cancel()
            await audit.stop(checkpoints)
        return 0
    finally:
        if launcher is not None:
            await launcher.close()
        await valkey.aclose()
        if http is not None:
            await http.aclose()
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
    # The migration role's password is read only when this service applies the migrations.
    names = [CREDENTIAL_FILE]
    if database_settings.migrate == "auto":
        names.append(MIGRATION_CREDENTIAL_FILE)
    try:
        passwords = [config.read_secret(settings.secrets_path, name) for name in names]
        # Only this service holds the master key; it does not start without a usable one
        # (secrets-and-crypto.md, "Key hierarchy"; T-STO-06).
        masters = envelope.MasterKeys.load(settings.secrets_path / envelope.MASTER_FOLDER)
        audit_key = audit.CheckpointKey.load(settings.secrets_path / AUDIT_KEY)
        # The rate limits' counters (authentication.md, "Rate limits").
        valkey_password = config.read_secret(
            settings.secrets_path, auth_setup.VALKEY_CREDENTIAL_FILE
        )
        # Without a public host name nothing can sign in, and the client secret is not needed.
        client_secret = (
            config.read_secret(settings.secrets_path, auth_setup.CLIENT_CREDENTIAL_FILE)
            if settings.hostname
            else None
        )
        # The bundled identity server's administration client: invitations (#57, decision 15).
        admin_secret = (
            config.read_secret(settings.secrets_path, auth_setup.ADMIN_CREDENTIAL_FILE)
            if settings.hostname and auth_setup.bundled_issuer(settings)
            else None
        )
    except (config.SecretError, envelope.MasterKeyError, AuditError) as error:
        return _refuse([str(error)])
    logs.configure(SERVICE, settings.log_level)
    context = tls.client_context(settings.secrets_path) if settings.internal_tls else None
    database = Database.connect(database_settings, passwords[0], tls=context)
    migrator = (
        Database.connect(database_settings, passwords[1], migration=True, tls=context)
        if len(passwords) == 2
        else None
    )
    return asyncio.run(
        _run(
            settings,
            database,
            migrator,
            audit_key,
            client_secret,
            valkey_password,
            masters,
            admin_secret,
        )
    )


if __name__ == "__main__":
    sys.exit(main())
