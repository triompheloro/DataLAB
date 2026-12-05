# SPDX-License-Identifier: AGPL-3.0-or-later
"""Datasets and their extract versions (WP-M2-02; query-engine.md, "Extracts").

- `dataset` is the type row of an object of type `dataset`, with the version readers see
  (`current_version_id`). The dataset API (WP-M2-17) fills the other columns.
- `dataset_version` is one immutable Parquet version: its directory, row count, size, schema and
  statistics (row count, and per column the distinct count, minimum, maximum and null count).
  A row is inserted and, in the same transaction, `dataset.current_version_id` is switched to
  it: the atomic switch of `FR-PREP-063`.
- `pinned` keeps a version a machine learning run uses (`FR-PREP-067`); `expires_at` is set when a
  newer version replaces it, and stays null while the version is current or pinned.
- The services' role may change only `pinned` and `expires_at` of a version, and remove one
  (retention and purge).

Revision: 0014. Previous: 0013. Never edited once merged (CLAUDE.md, "Code").
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "dataset",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("recipe_doc_id", sa.UUID(), nullable=True),
        sa.Column("storage", sa.Text(), server_default="extract", nullable=False),
        sa.Column("current_version_id", sa.UUID(), nullable=True),
        sa.Column("rls_enabled", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("access_through_documents", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("derived_from_secured", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("incremental", postgresql.JSONB(), nullable=True),
        sa.CheckConstraint("storage IN ('extract', 'live')", name=op.f("ck_dataset_storage")),
        sa.ForeignKeyConstraint(
            ["id"], ["object.id"], name=op.f("fk_dataset_id"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["recipe_doc_id"],
            ["document.id"],
            name=op.f("fk_dataset_recipe_doc_id"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dataset")),
    )
    op.create_table(
        "dataset_version",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("dataset_id", sa.UUID(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("path", sa.Text(), nullable=False),
        sa.Column("row_count", sa.BigInteger(), nullable=False),
        sa.Column("bytes", sa.BigInteger(), nullable=False),
        sa.Column("schema", postgresql.JSONB(), nullable=False),
        sa.Column("statistics", postgresql.JSONB(), nullable=False),
        sa.Column("pinned", sa.Boolean(), server_default="false", nullable=False),
        sa.Column(
            "created_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("expires_at", postgresql.TIMESTAMP(timezone=True), nullable=True),
        sa.CheckConstraint("number > 0", name=op.f("ck_dataset_version_number")),
        sa.CheckConstraint("row_count >= 0 AND bytes >= 0", name=op.f("ck_dataset_version_size")),
        # A pinned version never expires (FR-PREP-067).
        sa.CheckConstraint(
            "NOT pinned OR expires_at IS NULL", name=op.f("ck_dataset_version_pinned_no_expiry")
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id"],
            ["dataset.id"],
            name=op.f("fk_dataset_version_dataset_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dataset_version")),
        sa.UniqueConstraint("dataset_id", "number", name="uq_dataset_version_dataset_number"),
    )
    op.create_foreign_key(
        op.f("fk_dataset_current_version_id"),
        "dataset",
        "dataset_version",
        ["current_version_id"],
        ["id"],
    )
    op.execute("GRANT SELECT, INSERT, UPDATE ON dataset TO datalab_app")
    op.execute("GRANT SELECT, INSERT, DELETE ON dataset_version TO datalab_app")
    op.execute("GRANT UPDATE (pinned, expires_at) ON dataset_version TO datalab_app")


def downgrade() -> None:
    # Forward-only in production: the downgrade path is restore from backup (conventions.md).
    raise NotImplementedError("restore from backup")
