# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sign-ins in progress: the state, nonce and verifier between /auth/start and /auth/callback.

Revision: 0004. Previous: 0003. Never edited once merged (CLAUDE.md, "Code").
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sign_in_request",
        sa.Column("state_hash", sa.LargeBinary(), nullable=False),
        sa.Column("nonce", sa.Text(), nullable=False),
        sa.Column("code_verifier", sa.Text(), nullable=False),
        sa.Column("return_to", sa.Text(), nullable=False),
        sa.Column("reauthenticated_session_id", sa.UUID(), nullable=True),
        sa.Column(
            "created_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", postgresql.TIMESTAMP(timezone=True), nullable=False),
        sa.CheckConstraint(
            "octet_length(state_hash) = 32", name=op.f("ck_sign_in_request_state_hash")
        ),
        sa.ForeignKeyConstraint(
            ["reauthenticated_session_id"],
            ["session.id"],
            name=op.f("fk_sign_in_request_reauthenticated_session_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("state_hash", name=op.f("pk_sign_in_request")),
    )
    op.create_index(
        op.f("ix_sign_in_request_expires_at"), "sign_in_request", ["expires_at"], unique=False
    )
    # Written at start, read and deleted at the callback; never changed.
    op.execute("GRANT SELECT, INSERT, DELETE ON sign_in_request TO datalab_app")


def downgrade() -> None:
    # Forward-only in production: the downgrade path is restore from backup (conventions.md).
    raise NotImplementedError("restore from backup")
