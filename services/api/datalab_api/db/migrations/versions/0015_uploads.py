# SPDX-License-Identifier: AGPL-3.0-or-later
"""Uploaded files (WP-M2-03; FR-PREP-001, FR-PREP-010; NFR-SEC-009).

- `upload` is one file a user sends in parts and has parsed in a sandbox. The raw file and the
  Parquet file it becomes are in the file storage; the row holds the state (`receiving`,
  `complete`, `parsed`), the declared size, and the names and types of the columns of the last
  parse (no value), which replacing a file compares. `replaced_by` is the upload that took the
  place of this one as a source.
- Workspace row-level security as for the other tables of a workspace (migration 0007). The
  services' role may change only the state and what a parse found, and the replacement.

Revision: 0015. Previous: 0014. Never edited once merged (CLAUDE.md, "Code").
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None

# The condition of migration 0007, as a constant: no value is ever interpolated into it.
SCOPE = (
    "current_setting('datalab.all_workspaces', true) = 'on' OR workspace_id = ANY "
    "(string_to_array(nullif(current_setting('datalab.workspaces', true), ''), ',')::uuid[])"
)


def upgrade() -> None:
    op.create_table(
        "upload",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.Column("uploader_id", sa.UUID(), nullable=False),
        sa.Column("filename", sa.Text(), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("part_bytes", sa.Integer(), nullable=False),
        sa.Column("state", sa.Text(), server_default="receiving", nullable=False),
        sa.Column("columns", postgresql.JSONB(), nullable=True),
        sa.Column("row_count", sa.BigInteger(), nullable=True),
        sa.Column("parsed_bytes", sa.BigInteger(), nullable=True),
        sa.Column("replaced_by", sa.UUID(), nullable=True),
        sa.Column(
            "created_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "state IN ('receiving', 'complete', 'parsed')", name=op.f("ck_upload_state")
        ),
        sa.CheckConstraint("size_bytes >= 0 AND part_bytes > 0", name=op.f("ck_upload_size")),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspace.id"],
            name=op.f("fk_upload_workspace_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["uploader_id"], ["user.id"], name=op.f("fk_upload_uploader_id"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["replaced_by"], ["upload.id"], name=op.f("fk_upload_replaced_by"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_upload")),
    )
    op.create_index("ix_upload_workspace_id", "upload", ["workspace_id"])
    op.create_index("ix_upload_uploader_id", "upload", ["uploader_id"])
    op.execute("GRANT SELECT, INSERT ON upload TO datalab_app")
    op.execute(
        "GRANT UPDATE (state, columns, row_count, parsed_bytes, replaced_by, updated_at) "
        "ON upload TO datalab_app"
    )
    for statement in (
        'ALTER TABLE "upload" ENABLE ROW LEVEL SECURITY',
        'CREATE POLICY workspace_scope ON "upload" TO datalab_app '
        "USING (" + SCOPE + ") WITH CHECK (" + SCOPE + ")",
    ):
        op.execute(statement)


def downgrade() -> None:
    # Forward-only in production: the downgrade path is restore from backup (conventions.md).
    raise NotImplementedError("restore from backup")
