# SPDX-License-Identifier: AGPL-3.0-or-later
"""Row-level security on the tables that belong to one workspace (data-model.md, "Conventions for
the schema"; #49, decision 12).

The services' role sees and writes a row only when its transaction is scoped to the row's
workspace (`datalab.workspaces`, set by authz), or when authz reads across workspaces for itself
(`datalab.all_workspaces`). With neither, no row. The owner, who applies migrations, is not bound.

Revision: 0007. Previous: 0006. Never edited once merged (CLAUDE.md, "Code").
"""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

# Written out, not built: migrations hold no interpolated SQL (application-security.md).


def upgrade() -> None:
    for statement in (
        'ALTER TABLE "folder" ENABLE ROW LEVEL SECURITY',
        'CREATE POLICY workspace_scope ON "folder" TO datalab_app '
        "USING (current_setting('datalab.all_workspaces', true) = 'on' OR workspace_id = ANY "
        "(string_to_array(nullif(current_setting('datalab.workspaces', true), ''), ',')::uuid[])) "
        "WITH CHECK (current_setting('datalab.all_workspaces', true) = 'on' OR workspace_id = ANY "
        "(string_to_array(nullif(current_setting('datalab.workspaces', true), ''), ',')::uuid[]))",
        'ALTER TABLE "object" ENABLE ROW LEVEL SECURITY',
        'CREATE POLICY workspace_scope ON "object" TO datalab_app '
        "USING (current_setting('datalab.all_workspaces', true) = 'on' OR workspace_id = ANY "
        "(string_to_array(nullif(current_setting('datalab.workspaces', true), ''), ',')::uuid[])) "
        "WITH CHECK (current_setting('datalab.all_workspaces', true) = 'on' OR workspace_id = ANY "
        "(string_to_array(nullif(current_setting('datalab.workspaces', true), ''), ',')::uuid[]))",
        'ALTER TABLE "permission" ENABLE ROW LEVEL SECURITY',
        'CREATE POLICY workspace_scope ON "permission" TO datalab_app '
        "USING (current_setting('datalab.all_workspaces', true) = 'on' OR workspace_id = ANY "
        "(string_to_array(nullif(current_setting('datalab.workspaces', true), ''), ',')::uuid[])) "
        "WITH CHECK (current_setting('datalab.all_workspaces', true) = 'on' OR workspace_id = ANY "
        "(string_to_array(nullif(current_setting('datalab.workspaces', true), ''), ',')::uuid[]))",
        'ALTER TABLE "workspace_permission" ENABLE ROW LEVEL SECURITY',
        'CREATE POLICY workspace_scope ON "workspace_permission" TO datalab_app '
        "USING (current_setting('datalab.all_workspaces', true) = 'on' OR workspace_id = ANY "
        "(string_to_array(nullif(current_setting('datalab.workspaces', true), ''), ',')::uuid[])) "
        "WITH CHECK (current_setting('datalab.all_workspaces', true) = 'on' OR workspace_id = ANY "
        "(string_to_array(nullif(current_setting('datalab.workspaces', true), ''), ',')::uuid[]))",
        'ALTER TABLE "secret" ENABLE ROW LEVEL SECURITY',
        'CREATE POLICY workspace_scope ON "secret" TO datalab_app '
        "USING (current_setting('datalab.all_workspaces', true) = 'on' OR workspace_id = ANY "
        "(string_to_array(nullif(current_setting('datalab.workspaces', true), ''), ',')::uuid[])) "
        "WITH CHECK (current_setting('datalab.all_workspaces', true) = 'on' OR workspace_id = ANY "
        "(string_to_array(nullif(current_setting('datalab.workspaces', true), ''), ',')::uuid[]))",
    ):
        op.execute(statement)


def downgrade() -> None:
    # Forward-only in production: the downgrade path is restore from backup (conventions.md).
    raise NotImplementedError("restore from backup")
