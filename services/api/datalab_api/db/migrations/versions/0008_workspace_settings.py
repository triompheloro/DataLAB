# SPDX-License-Identifier: AGPL-3.0-or-later
"""Workspace description and version; platform settings (#57, decisions 3, 4 and 9).

- `workspace.version` starts at 1 and grows with every change: the ETag is `W/"<version>"`.
- `idempotency_key` keeps for 24 hours the first answer to a creating `POST` sent with an
  `Idempotency-Key` header, per user (conventions.md, "Concurrency").
- `platform_setting` holds one value per name; `workspace_creation` says who may create
  workspaces (`everyone` or `platform_admins`, the default when absent).

Revision: 0008. Previous: 0007. Never edited once merged (CLAUDE.md, "Code").
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "workspace", sa.Column("description", sa.Text(), server_default="", nullable=False)
    )
    op.add_column(
        "workspace", sa.Column("version", sa.Integer(), server_default="1", nullable=False)
    )
    op.create_check_constraint(op.f("ck_workspace_version"), "workspace", "version > 0")
    op.create_table(
        "platform_setting",
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("value", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("updated_at", postgresql.TIMESTAMP(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("name", name=op.f("pk_platform_setting")),
    )
    # Read by every service that applies a setting; written by the platform settings (WP-M1-18).
    op.execute("GRANT SELECT, INSERT, UPDATE ON platform_setting TO datalab_app")
    # Names and dates of secrets are readable; values never (#57, decision 12).
    for name in ("created_at", "updated_at"):
        op.add_column(
            "secret",
            sa.Column(
                name,
                postgresql.TIMESTAMP(timezone=True),
                server_default=sa.text("now()"),
                nullable=False,
            ),
        )
    op.create_table(
        "idempotency_key",
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("key", sa.Text(), nullable=False),
        sa.Column("request_digest", sa.Text(), nullable=False),
        sa.Column("status", sa.Integer(), nullable=True),
        sa.Column("body", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("headers", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("expires_at", postgresql.TIMESTAMP(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["user.id"],
            name=op.f("fk_idempotency_key_user_id_user"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", "key", name=op.f("pk_idempotency_key")),
    )
    op.create_index(
        op.f("ix_idempotency_key_expires_at"), "idempotency_key", ["expires_at"], unique=False
    )
    # Claimed, completed and replaced when expired by the API.
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON idempotency_key TO datalab_app")


def downgrade() -> None:
    # Forward-only in production: the downgrade path is restore from backup (conventions.md).
    raise NotImplementedError("restore from backup")
