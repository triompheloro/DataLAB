# SPDX-License-Identifier: AGPL-3.0-or-later
"""The command channel to the sync service (WP-M1-41; #172, decisions 2 and 10).

- The API service never writes a draft: the sync service is its only writer (#158, decision 13).
  To restore a version or discard changes, the API service inserts a row into `doc_command` and
  the sync service handles it in the document's single writer. A row is durable, so a command that
  arrives while the service is down is handled at its start.
- `kind` is `restore` (to version `version_number`), `discard` (a restore to the published
  version, which the API service resolves when it inserts the row) or `announce` (a named version
  or a publication the API service wrote: the sync service tells the connected editors).
- The sync service answers in place: `applied_seq` and `result_version` are set in the statement
  that stores the command's update and its restored version, so that a command handled twice
  changes the draft once; then `status` becomes `done` or `failed` (with the reason). Nothing
  else of a row changes, and no row is removed except with its document.
- An insert notifies `datalab_sync_command` with the command's id, in the inserting transaction.

Revision: 0013. Previous: 0012. Never edited once merged (CLAUDE.md, "Code").
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

# The condition of migration 0007, as a constant: no value is ever interpolated into it.
SCOPE = (
    "current_setting('datalab.all_workspaces', true) = 'on' OR workspace_id = ANY "
    "(string_to_array(nullif(current_setting('datalab.workspaces', true), ''), ',')::uuid[])"
)


def upgrade() -> None:
    op.create_table(
        "doc_command",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("document_id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("requested_by", sa.UUID(), nullable=True),
        sa.Column("status", sa.Text(), server_default="pending", nullable=False),
        sa.Column("applied_seq", sa.BigInteger(), nullable=True),
        sa.Column("result_version", sa.Integer(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("handled_at", postgresql.TIMESTAMP(timezone=True), nullable=True),
        sa.CheckConstraint(
            "kind IN ('restore', 'discard', 'announce')", name=op.f("ck_doc_command_kind")
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'done', 'failed')", name=op.f("ck_doc_command_status")
        ),
        sa.CheckConstraint("version_number > 0", name=op.f("ck_doc_command_version_number")),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["document.id"],
            name=op.f("fk_doc_command_document_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspace.id"],
            name=op.f("fk_doc_command_workspace_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"],
            ["user.id"],
            name=op.f("fk_doc_command_requested_by"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_doc_command")),
    )
    op.create_index("ix_doc_command_workspace_id", "doc_command", ["workspace_id"])
    op.create_index("ix_doc_command_document_id", "doc_command", ["document_id"])
    op.create_index("ix_doc_command_status_created_at", "doc_command", ["status", "created_at"])

    # The API service writes a command and reads its answer; the sync service reads commands and
    # answers them, and changes nothing else of a row.
    op.execute("GRANT SELECT, INSERT ON doc_command TO datalab_app")
    op.execute("GRANT SELECT ON doc_command TO datalab_sync")
    op.execute(
        "GRANT UPDATE (applied_seq, status, result_version, reason, handled_at) "
        "ON doc_command TO datalab_sync"
    )
    for statement in (
        'ALTER TABLE "doc_command" ENABLE ROW LEVEL SECURITY',
        'CREATE POLICY workspace_scope ON "doc_command" TO datalab_app '
        "USING (" + SCOPE + ") WITH CHECK (" + SCOPE + ")",
        'CREATE POLICY sync_access ON "doc_command" TO datalab_sync USING (true) WITH CHECK (true)',
    ):
        op.execute(statement)

    # The notification goes out when the inserting transaction commits, never before the row can
    # be read.
    op.execute(
        "CREATE FUNCTION notify_sync_command() RETURNS trigger LANGUAGE plpgsql AS "
        "$$ BEGIN PERFORM pg_notify('datalab_sync_command', NEW.id::text); RETURN NULL; END $$"
    )
    op.execute(
        "CREATE TRIGGER doc_command_notify AFTER INSERT ON doc_command "
        "FOR EACH ROW EXECUTE FUNCTION notify_sync_command()"
    )


def downgrade() -> None:
    # Forward-only in production: the downgrade path is restore from backup (conventions.md).
    raise NotImplementedError("restore from backup")
