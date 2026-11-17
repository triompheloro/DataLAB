# SPDX-License-Identifier: AGPL-3.0-or-later
"""Alembic environment: migrations run on the connection `datalab_api.db.migrate` provides."""

from alembic import context
from datalab_api.db.tables import metadata
from sqlalchemy.engine import Connection

connection = context.config.attributes.get("connection")
if not isinstance(connection, Connection):
    raise RuntimeError("migrations run only through datalab_api.db.migrate")
context.configure(connection=connection, target_metadata=metadata, transaction_per_migration=True)
with context.begin_transaction():
    context.run_migrations()
