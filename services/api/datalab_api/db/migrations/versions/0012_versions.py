# SPDX-License-Identifier: AGPL-3.0-or-later
"""Versions and publication of documents (WP-M1-40; #172, decision 1; collaboration.md,
"Versions and publishing").

- `materialised` holds the exact bytes the core produced (#172, decision 12): `jsonb` refuses a NUL
  that the core accepts in text.
- `doc_version` holds the history of a document: the CRDT state, its materialised content, the last
  update it covers, the users of the updates since the previous version, and whether the version
  was published. A version never changes once written: the services' role and the sync service's
  role may only read and insert rows.
- `document.published_version_id` is the version viewers and dependent documents read.
- The sync service cuts the automatic versions, so its role may insert into `doc_version` and read
  it, and nothing else of it. The API service names versions and publishes.
- `doc_version` is under the same workspace policy as `document`, and the sync service's role
  reaches every row.

Revision: 0012. Previous: 0011. Never edited once merged (CLAUDE.md, "Code").
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

# The condition of migration 0007, as a constant: no value is ever interpolated into it.
SCOPE = (
    "current_setting('datalab.all_workspaces', true) = 'on' OR workspace_id = ANY "
    "(string_to_array(nullif(current_setting('datalab.workspaces', true), ''), ',')::uuid[])"
)


def upgrade() -> None:
    op.create_table(
        "doc_version",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("document_id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("state", sa.LargeBinary(), nullable=False),
        sa.Column("materialised", sa.LargeBinary(), nullable=False),
        sa.Column("covered_seq", sa.BigInteger(), nullable=False),
        sa.Column(
            "authors",
            postgresql.ARRAY(sa.UUID()),
            server_default=sa.text("'{}'::uuid[]"),
            nullable=False,
        ),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=True),
        sa.Column("is_published", sa.Boolean(), server_default="false", nullable=False),
        sa.Column(
            "at", postgresql.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("kind IN ('automatic', 'named')", name=op.f("ck_doc_version_kind")),
        sa.CheckConstraint("number > 0", name=op.f("ck_doc_version_number")),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["document.id"],
            name=op.f("fk_doc_version_document_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspace.id"],
            name=op.f("fk_doc_version_workspace_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_doc_version")),
        # The number is the version's place in the document's history: two writers never share one.
        sa.UniqueConstraint("document_id", "number", name="uq_doc_version_document_number"),
    )
    op.create_index("ix_doc_version_workspace_id", "doc_version", ["workspace_id"])
    op.add_column("document", sa.Column("published_version_id", sa.UUID(), nullable=True))
    op.create_foreign_key(
        op.f("fk_document_published_version_id"),
        "document",
        "doc_version",
        ["published_version_id"],
        ["id"],
        ondelete="SET NULL",
    )

    # Rows are read and inserted, never changed or deleted: the history is immutable. The
    # published pointer is the one thing of a document the API service changes.
    op.execute("GRANT SELECT, INSERT ON doc_version TO datalab_app")
    op.execute("GRANT UPDATE (published_version_id) ON document TO datalab_app")
    op.execute("GRANT SELECT, INSERT ON doc_version TO datalab_sync")
    for statement in (
        'ALTER TABLE "doc_version" ENABLE ROW LEVEL SECURITY',
        'CREATE POLICY workspace_scope ON "doc_version" TO datalab_app '
        "USING (" + SCOPE + ") WITH CHECK (" + SCOPE + ")",
        'CREATE POLICY sync_access ON "doc_version" TO datalab_sync USING (true) WITH CHECK (true)',
    ):
        op.execute(statement)


def downgrade() -> None:
    # Forward-only in production: the downgrade path is restore from backup (conventions.md).
    raise NotImplementedError("restore from backup")
