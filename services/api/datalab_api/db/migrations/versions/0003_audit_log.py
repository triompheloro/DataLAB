# SPDX-License-Identifier: AGPL-3.0-or-later
"""Audit log: the append-only entries and checkpoints of audit.md.

Revision: 0003. Previous: 0002. Never edited once merged (CLAUDE.md, "Code").
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "audit_checkpoint",
        sa.Column("seq", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("hash", sa.LargeBinary(), nullable=False),
        sa.Column("time", postgresql.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("key_id", sa.Text(), nullable=False),
        sa.Column("mac", sa.LargeBinary(), nullable=False),
        sa.PrimaryKeyConstraint("seq", name=op.f("pk_audit_checkpoint")),
    )
    op.create_table(
        "audit_event",
        sa.Column("seq", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("time", postgresql.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("actor_id", sa.UUID(), nullable=True),
        sa.Column("actor_type", sa.Text(), nullable=False),
        sa.Column("on_behalf_of", sa.UUID(), nullable=True),
        sa.Column("auth", sa.Text(), nullable=False),
        sa.Column("auth_token_id", sa.UUID(), nullable=True),
        sa.Column("source_addr", postgresql.INET(), nullable=True),
        sa.Column("event", sa.Text(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=True),
        sa.Column("object_type", sa.Text(), nullable=True),
        sa.Column("object_id", sa.UUID(), nullable=True),
        sa.Column("outcome", sa.Text(), nullable=False),
        sa.Column("correlation_id", sa.Text(), nullable=True),
        sa.Column(
            "details",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("prev_hash", sa.LargeBinary(), nullable=False),
        sa.Column("hash", sa.LargeBinary(), nullable=False),
        sa.CheckConstraint(
            "actor_type IN ('user', 'system', 'scheduler', 'operator')",
            name=op.f("ck_audit_event_actor_type"),
        ),
        sa.CheckConstraint(
            "auth IN ('session', 'api_token', 'sandbox_token', 'service')",
            name=op.f("ck_audit_event_auth"),
        ),
        sa.CheckConstraint(
            "outcome IN ('success', 'denied', 'error')", name=op.f("ck_audit_event_outcome")
        ),
        sa.PrimaryKeyConstraint("seq", name=op.f("pk_audit_event")),
    )
    op.create_index("ix_audit_event_actor_id", "audit_event", ["actor_id"], unique=False)
    op.create_index("ix_audit_event_time", "audit_event", ["time"], unique=False)
    op.create_index("ix_audit_event_workspace_id", "audit_event", ["workspace_id"], unique=False)

    # The services' role writes and reads entries, never changes or removes them (FR-WS-052);
    # retention will use a role of its own (audit.md, "Writing").
    op.execute("GRANT SELECT, INSERT ON audit_event, audit_checkpoint TO datalab_app")


def downgrade() -> None:
    # Forward-only in production: the downgrade path is restore from backup (conventions.md).
    raise NotImplementedError("restore from backup")
