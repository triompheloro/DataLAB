# SPDX-License-Identifier: AGPL-3.0-or-later
"""${message}

Revision: ${up_revision}
Previous: ${down_revision | comma,n}
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = ${repr(up_revision)}
down_revision = ${repr(down_revision)}
branch_labels = None
depends_on = None


def upgrade() -> None:
    ${upgrades if upgrades else "pass"}


def downgrade() -> None:
    # Forward-only in production: the downgrade path is restore from backup (conventions.md).
    raise NotImplementedError("restore from backup")
