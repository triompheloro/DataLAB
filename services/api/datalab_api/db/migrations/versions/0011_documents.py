# SPDX-License-Identifier: AGPL-3.0-or-later
"""Documents and what the sync service shares with the API service (#158, decisions 1 to 6).

- `document` and `doc_update` hold the editable content of an object (data-model.md); both carry
  `workspace_id`, and the `workspace_scope` policy covers them for the services' role. A second
  policy gives the sync service's role every row: the document token authorises each connection.
- `doc_session` lists the connections the sync service holds, `token_key` the public keys that
  verify document tokens, `audit_inbox` the refusals the sync service reports for the audit log.
- `datalab_sync` is the sync service's role, created with the other roles at install
  (`images/postgres/initdb`). It gets exactly the statements of decision 6 and is a member of no
  other role.
- A trigger on each table whose change can reduce someone's access, and on a new `doc_session`
  (a token issued before the change may still be valid), notifies
  `datalab_permissions` in the same transaction, so that the API service rechecks the open
  sessions (decision 4).

Revision: 0011. Previous: 0010. Never edited once merged (CLAUDE.md, "Code").
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

# The condition of migration 0007, as a constant: no value is ever interpolated into it.
SCOPE = (
    "current_setting('datalab.all_workspaces', true) = 'on' OR workspace_id = ANY "
    "(string_to_array(nullif(current_setting('datalab.workspaces', true), ''), ',')::uuid[])"
)


def upgrade() -> None:
    op.create_table(
        "document",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("schema_version", sa.Integer(), nullable=False),
        sa.Column("snapshot", sa.LargeBinary(), nullable=False),
        sa.Column("snapshot_seq", sa.BigInteger(), server_default="0", nullable=False),
        sa.ForeignKeyConstraint(
            ["id"], ["object.id"], name=op.f("fk_document_id_object"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspace.id"],
            name=op.f("fk_document_workspace_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_document")),
    )
    op.create_index("ix_document_workspace_id", "document", ["workspace_id"])
    op.create_table(
        "doc_update",
        sa.Column("seq", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("document_id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.Column("update", sa.LargeBinary(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=True),
        sa.Column(
            "at", postgresql.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["document.id"],
            name=op.f("fk_doc_update_document_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspace.id"],
            name=op.f("fk_doc_update_workspace_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["user.id"], name=op.f("fk_doc_update_user_id"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("seq", name=op.f("pk_doc_update")),
    )
    op.create_index("ix_doc_update_document_id_seq", "doc_update", ["document_id", "seq"])
    op.create_index("ix_doc_update_workspace_id", "doc_update", ["workspace_id"])
    op.create_table(
        "doc_session",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("document_id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("access", sa.Text(), nullable=False),
        sa.Column("opened_at", postgresql.TIMESTAMP(timezone=True), nullable=False),
        sa.CheckConstraint("access IN ('read', 'write')", name=op.f("ck_doc_session_access")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_doc_session")),
    )
    op.create_index("ix_doc_session_document_id", "doc_session", ["document_id"])
    op.create_table(
        "token_key",
        sa.Column("kid", sa.Text(), nullable=False),
        sa.Column("public_key", sa.LargeBinary(), nullable=False),
        sa.Column(
            "created_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint("octet_length(public_key) = 32", name=op.f("ck_token_key_public_key")),
        sa.PrimaryKeyConstraint("kid", name=op.f("pk_token_key")),
    )
    op.create_table(
        "audit_inbox",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("event", sa.Text(), nullable=False),
        sa.Column(
            "details",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "at", postgresql.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "event IN ('document.token_refused')", name=op.f("ck_audit_inbox_event")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_inbox")),
    )

    # The services' role: what each table needs of it, no more.
    op.execute("GRANT SELECT, INSERT ON document TO datalab_app")
    op.execute("GRANT SELECT ON doc_update, doc_session TO datalab_app")
    op.execute("GRANT SELECT, INSERT, DELETE ON token_key TO datalab_app")
    op.execute("GRANT SELECT, DELETE ON audit_inbox TO datalab_app")
    for statement in (
        'ALTER TABLE "document" ENABLE ROW LEVEL SECURITY',
        'CREATE POLICY workspace_scope ON "document" TO datalab_app '
        "USING (" + SCOPE + ") WITH CHECK (" + SCOPE + ")",
        'CREATE POLICY sync_access ON "document" TO datalab_sync USING (true) WITH CHECK (true)',
        'ALTER TABLE "doc_update" ENABLE ROW LEVEL SECURITY',
        'CREATE POLICY workspace_scope ON "doc_update" TO datalab_app '
        "USING (" + SCOPE + ") WITH CHECK (" + SCOPE + ")",
        'CREATE POLICY sync_access ON "doc_update" TO datalab_sync USING (true) WITH CHECK (true)',
    ):
        op.execute(statement)

    # The sync service's role (decision 6), and nothing else.
    op.execute(
        "DO $$ BEGIN EXECUTE format('GRANT USAGE ON SCHEMA %I TO datalab_sync', "
        "current_schema()); END $$"
    )
    op.execute("GRANT SELECT ON document TO datalab_sync")
    op.execute("GRANT UPDATE (snapshot, snapshot_seq, schema_version) ON document TO datalab_sync")
    op.execute("GRANT SELECT, INSERT, DELETE ON doc_update, doc_session TO datalab_sync")
    op.execute("GRANT SELECT ON token_key TO datalab_sync")
    op.execute("GRANT INSERT ON audit_inbox TO datalab_sync")

    # Decision 4: a change that can reduce access tells the API service, in its transaction.
    op.execute(
        "CREATE FUNCTION notify_permissions() RETURNS trigger LANGUAGE plpgsql AS "
        "$$ BEGIN PERFORM pg_notify('datalab_permissions', ''); RETURN NULL; END $$"
    )
    for statement in (
        "CREATE TRIGGER permission_notify AFTER UPDATE OR DELETE ON permission "
        "FOR EACH STATEMENT EXECUTE FUNCTION notify_permissions()",
        "CREATE TRIGGER workspace_member_notify AFTER UPDATE OR DELETE ON workspace_member "
        "FOR EACH STATEMENT EXECUTE FUNCTION notify_permissions()",
        "CREATE TRIGGER group_member_notify AFTER UPDATE OR DELETE ON group_member "
        "FOR EACH STATEMENT EXECUTE FUNCTION notify_permissions()",
        'CREATE TRIGGER user_notify AFTER UPDATE OF status OR DELETE ON "user" '
        "FOR EACH STATEMENT EXECUTE FUNCTION notify_permissions()",
        "CREATE TRIGGER object_notify AFTER UPDATE OF folder_id, owner_id, deleted_at "
        "OR DELETE ON object FOR EACH STATEMENT EXECUTE FUNCTION notify_permissions()",
        # A session opened after a change, with a token issued before it, is rechecked at once.
        "CREATE TRIGGER doc_session_notify AFTER INSERT ON doc_session "
        "FOR EACH STATEMENT EXECUTE FUNCTION notify_permissions()",
        "CREATE TRIGGER folder_notify AFTER UPDATE OF parent_id, deleted_at OR DELETE ON folder "
        "FOR EACH STATEMENT EXECUTE FUNCTION notify_permissions()",
    ):
        op.execute(statement)


def downgrade() -> None:
    # Forward-only in production: the downgrade path is restore from backup (conventions.md).
    raise NotImplementedError("restore from backup")
