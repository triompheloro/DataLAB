# SPDX-License-Identifier: AGPL-3.0-or-later
"""Workspace description, default theme and version; platform settings (#57, decisions 3 and 4).

- `workspace.version` starts at 1 and grows with every change: the ETag is `W/"<version>"`.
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
    op.add_column("workspace", sa.Column("default_theme", sa.Text(), nullable=True))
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


def downgrade() -> None:
    # Forward-only in production: the downgrade path is restore from backup (conventions.md).
    raise NotImplementedError("restore from backup")
