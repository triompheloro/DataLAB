# SPDX-License-Identifier: AGPL-3.0-or-later
"""Connections to source databases (WP-M2-04; FR-PREP-004, FR-PREP-006).

- `connection` is the type row of an object of type `connection`: the connector's type identifier
  (`driver`), the settings (host, port, database, TLS choice and custom authority: never a
  credential) and the credentials, sealed by the secrets envelope of the workspace
  (`credentials_enc`, secrets-and-crypto.md).
- Workspace row-level security as for the other tables of a workspace (migration 0007). The
  services' role may insert a row and change its settings and credentials; a row goes with its
  object by the foreign key.

Revision: 0016. Previous: 0015. Never edited once merged (CLAUDE.md, "Code").
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None

# The condition of migration 0007, as a constant: no value is ever interpolated into it.
SCOPE = (
    "current_setting('datalab.all_workspaces', true) = 'on' OR workspace_id = ANY "
    "(string_to_array(nullif(current_setting('datalab.workspaces', true), ''), ',')::uuid[])"
)


def upgrade() -> None:
    op.create_table(
        "connection",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.Column("driver", sa.Text(), nullable=False),
        sa.Column("settings", postgresql.JSONB(), nullable=False),
        sa.Column("credentials_enc", sa.LargeBinary(), nullable=False),
        sa.ForeignKeyConstraint(
            ["id"], ["object.id"], name=op.f("fk_connection_id"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspace.id"],
            name=op.f("fk_connection_workspace_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_connection")),
    )
    op.create_index("ix_connection_workspace_id", "connection", ["workspace_id"])
    op.execute("GRANT SELECT, INSERT ON connection TO datalab_app")
    op.execute("GRANT UPDATE (settings, credentials_enc) ON connection TO datalab_app")
    for statement in (
        'ALTER TABLE "connection" ENABLE ROW LEVEL SECURITY',
        'CREATE POLICY workspace_scope ON "connection" TO datalab_app '
        "USING (" + SCOPE + ") WITH CHECK (" + SCOPE + ")",
    ):
        op.execute(statement)


def downgrade() -> None:
    # Forward-only in production: the downgrade path is restore from backup (conventions.md).
    raise NotImplementedError("restore from backup")
