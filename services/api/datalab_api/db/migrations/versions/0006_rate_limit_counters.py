# SPDX-License-Identifier: AGPL-3.0-or-later
"""The sign-in rate limits' counters while Valkey does not answer (authentication.md, "Rate
limits").

Revision: 0006. Previous: 0005. Never edited once merged (CLAUDE.md, "Code").
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "rate_limit_counter",
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.Column("expires_at", postgresql.TIMESTAMP(timezone=True), nullable=False),
        sa.CheckConstraint("count > 0", name=op.f("ck_rate_limit_counter_count")),
        sa.PrimaryKeyConstraint("name", name=op.f("pk_rate_limit_counter")),
    )
    op.create_index(
        op.f("ix_rate_limit_counter_expires_at"),
        "rate_limit_counter",
        ["expires_at"],
        unique=False,
    )
    # Counted and removed by the API; never read otherwise.
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON rate_limit_counter TO datalab_app")


def downgrade() -> None:
    # Forward-only in production: the downgrade path is restore from backup (conventions.md).
    raise NotImplementedError("restore from backup")
