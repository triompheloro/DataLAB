# SPDX-License-Identifier: AGPL-3.0-or-later
"""Encryption keys: the wrapped platform and workspace keys of secrets-and-crypto.md.

Revision: 0002. Previous: 0001. Never edited once merged (CLAUDE.md, "Code").
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "encryption_key",
        sa.Column("key_id", sa.UUID(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=True),
        sa.Column("master_key_id", sa.Text(), nullable=False),
        sa.Column("wrapped", sa.LargeBinary(), nullable=False),
        sa.Column(
            "created_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("retired_at", postgresql.TIMESTAMP(timezone=True), nullable=True),
        sa.CheckConstraint(
            "master_key_id ~ '^[0-9a-f]{32}$'", name=op.f("ck_encryption_key_master_key_id")
        ),
        sa.CheckConstraint("version >= 1", name=op.f("ck_encryption_key_version")),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspace.id"],
            name=op.f("fk_encryption_key_workspace_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("key_id", "version", name=op.f("pk_encryption_key")),
        sa.UniqueConstraint(
            "workspace_id",
            "version",
            name="uq_encryption_key_workspace_id_version",
            postgresql_nulls_not_distinct=True,
        ),
    )
    # The services' role reads and writes keys (re-wrapping updates them); never the schema.
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON encryption_key TO datalab_app")


def downgrade() -> None:
    # Forward-only in production: the downgrade path is restore from backup (conventions.md).
    raise NotImplementedError("restore from backup")
