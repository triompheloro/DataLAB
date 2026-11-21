# SPDX-License-Identifier: AGPL-3.0-or-later
"""The catalogue: versions and dates, visits and favourites (#63, decisions 5 and 12).

- `object.version` and `folder.version` start at 1 and grow with every change to metadata or
  grants: the ETag is `W/"<version>"`.
- `object.created_at` and `updated_at` are the dates of the common envelope.
- `object_visit` keeps each user's last visit of an object (`/me/recent`); `favourite` their
  favourites (`/me/favourites`). Both go with the user or the object.

Revision: 0009. Previous: 0008. Never edited once merged (CLAUDE.md, "Code").
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("object", sa.Column("version", sa.Integer(), server_default="1", nullable=False))
    op.create_check_constraint(op.f("ck_object_version"), "object", "version > 0")
    op.add_column("folder", sa.Column("version", sa.Integer(), server_default="1", nullable=False))
    op.create_check_constraint(op.f("ck_folder_version"), "folder", "version > 0")
    for name in ("created_at", "updated_at"):
        op.add_column(
            "object",
            sa.Column(
                name,
                postgresql.TIMESTAMP(timezone=True),
                server_default=sa.text("now()"),
                nullable=False,
            ),
        )
    op.create_table(
        "object_visit",
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("object_id", sa.UUID(), nullable=False),
        sa.Column("visited_at", postgresql.TIMESTAMP(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"], ["user.id"], name=op.f("fk_object_visit_user_id_user"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["object_id"],
            ["object.id"],
            name=op.f("fk_object_visit_object_id_object"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", "object_id", name=op.f("pk_object_visit")),
    )
    op.create_index("ix_object_visit_user_id_visited_at", "object_visit", ["user_id", "visited_at"])
    op.create_table(
        "favourite",
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("object_id", sa.UUID(), nullable=False),
        sa.Column("created_at", postgresql.TIMESTAMP(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"], ["user.id"], name=op.f("fk_favourite_user_id_user"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["object_id"],
            ["object.id"],
            name=op.f("fk_favourite_object_id_object"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", "object_id", name=op.f("pk_favourite")),
    )
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON object_visit, favourite TO datalab_app")


def downgrade() -> None:
    # Forward-only in production: the downgrade path is restore from backup (conventions.md).
    raise NotImplementedError("restore from backup")
