# SPDX-License-Identifier: AGPL-3.0-or-later
"""The identity token of a session, sealed, for sign-out (#89; authentication.md, "Identity
token at sign-out").

`session.id_token` holds the token the callback received, sealed with the secrets envelope, only
to name the session to the identity server in `id_token_hint`. A revoked session never holds it.

Revision: 0010. Previous: 0009. Never edited once merged (CLAUDE.md, "Code").
"""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("session", sa.Column("id_token", sa.LargeBinary(), nullable=True))
    op.create_check_constraint(
        op.f("ck_session_id_token_revoked"), "session", "revoked_at IS NULL OR id_token IS NULL"
    )


def downgrade() -> None:
    # Forward-only in production: the downgrade path is restore from backup (conventions.md).
    raise NotImplementedError("restore from backup")
