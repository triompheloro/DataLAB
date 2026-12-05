# SPDX-License-Identifier: AGPL-3.0-or-later
"""Table definitions of the metadata database: identity and access (data-model.md).

Only this package defines tables (repository.md, backend rule 3). The migrations in `migrations/`
create them; a test checks that both agree with each other and with data-model.md.
"""

from typing import Final

from sqlalchemy import (
    ARRAY,
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    Integer,
    LargeBinary,
    MetaData,
    PrimaryKeyConstraint,
    Table,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import CIDR, INET, JSONB, TIMESTAMP, TSVECTOR, UUID

# Constraint names follow one pattern, so that later migrations can refer to them.
NAMING: Final = {
    "pk": "pk_%(table_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
}
metadata = MetaData(naming_convention=NAMING)

ORIGINS: Final = ("local", "federated")
ROLES: Final = ("administrator", "editor", "viewer")
OBJECT_TYPES: Final = (
    "connection",
    "dataset",
    "data_model",
    "sheet",
    "dashboard",
    "notebook",
    "experiment",
    "registered_model",
)
LEVELS: Final = ("view", "edit", "manage")
SCOPES: Final = ("read", "write", "run", "admin")
# authorization.md, "Capabilities".
CAPABILITIES: Final = (
    "connection.use",
    "data.export",
    "data.sensitive",
    "code.run",
    "compute.gpu",
    "model.register",
    "model.promote",
    "environment.build",
    "secret.manage",
)


def one_of(column: str, values: tuple[str, ...]) -> str:
    listed = ", ".join(f"'{value}'" for value in values)
    return f"{column} IN ({listed})"


def uuid_pk() -> Column[object]:
    # UUIDv7, time-ordered, made by the application (data-model.md, "Conventions").
    return Column("id", UUID(as_uuid=True), primary_key=True)


def timestamp(name: str, *, nullable: bool = True, now: bool = False) -> Column[object]:
    return Column(
        name,
        TIMESTAMP(timezone=True),
        nullable=nullable,
        server_default=func.now() if now else None,
    )


def fk(name: str, target: str, *, nullable: bool = False, cascade: bool = True) -> Column[object]:
    return Column(
        name,
        UUID(as_uuid=True),
        ForeignKey(target, ondelete="CASCADE" if cascade else "RESTRICT"),
        nullable=nullable,
    )


user = Table(
    "user",
    metadata,
    uuid_pk(),
    Column("email", Text, nullable=False),
    Column("display_name", Text, nullable=False),
    Column("subject", Text, nullable=False, unique=True),
    Column("origin", Text, nullable=False),
    Column("status", Text, nullable=False, server_default="active"),
    Column("is_platform_admin", Boolean, nullable=False, server_default="false"),
    timestamp("last_sign_in"),
    # The user's own settings (FR-NAV-006, -007): language, regional format, theme, density.
    Column("preferences", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    CheckConstraint(one_of("origin", ORIGINS), name="origin"),
    CheckConstraint(one_of("status", ("active", "deactivated")), name="status"),
    # Emails are unique compared case-insensitively (authentication.md).
    Index("uq_user_email_lower", func.lower(text("email")), unique=True),
)

group = Table(
    "group",
    metadata,
    uuid_pk(),
    Column("name", Text, nullable=False),
    Column("origin", Text, nullable=False),
    CheckConstraint(one_of("origin", ORIGINS), name="origin"),
    # A local group and a group of the identity provider may share a name.
    UniqueConstraint("origin", "name", name="uq_group_origin_name"),
)

group_member = Table(
    "group_member",
    metadata,
    fk("group_id", "group.id"),
    fk("user_id", "user.id"),
    PrimaryKeyConstraint("group_id", "user_id"),
    Index("ix_group_member_user_id", "user_id"),
)

user_attribute = Table(
    "user_attribute",
    metadata,
    fk("user_id", "user.id"),
    Column("name", Text, nullable=False),
    Column("value", Text, nullable=False),
    Column("source", Text, nullable=False),
    PrimaryKeyConstraint("user_id", "name"),
    CheckConstraint(one_of("source", ("administrator", "identity_provider")), name="source"),
)

session = Table(
    "session",
    metadata,
    uuid_pk(),
    fk("user_id", "user.id"),
    Column("token_hash", LargeBinary, nullable=False, unique=True),
    Column("idp_session_id", Text),
    Column("auth_method", Text, nullable=False),
    Column("two_factor", Boolean, nullable=False),
    timestamp("authenticated_at", nullable=False, now=True),
    Column("address", INET),
    Column("user_agent", Text),
    timestamp("created_at", nullable=False, now=True),
    timestamp("last_activity_at", nullable=False, now=True),
    timestamp("expires_at", nullable=False),
    timestamp("revoked_at"),
    # The identity token, sealed (authentication.md, "Identity token at sign-out").
    Column("id_token", LargeBinary),
    CheckConstraint(one_of("auth_method", ORIGINS), name="auth_method"),
    CheckConstraint("octet_length(token_hash) = 32", name="token_hash"),
    CheckConstraint("revoked_at IS NULL OR id_token IS NULL", name="id_token_revoked"),
    Index("ix_session_user_id", "user_id"),
    Index("ix_session_idp_session_id", "idp_session_id"),
)

# A sign-in in progress (authentication.md, "Sessions"): created by /auth/start, used once by
# /auth/callback, valid 10 minutes. Only the SHA-256 of its state is kept; the state also sits in
# a cookie of the browser that started it.
sign_in_request = Table(
    "sign_in_request",
    metadata,
    Column("state_hash", LargeBinary, primary_key=True),
    Column("nonce", Text, nullable=False),
    Column("code_verifier", Text, nullable=False),
    Column("return_to", Text, nullable=False),
    fk("reauthenticated_session_id", "session.id", nullable=True),
    timestamp("created_at", nullable=False, now=True),
    timestamp("expires_at", nullable=False),
    CheckConstraint("octet_length(state_hash) = 32", name="state_hash"),
    Index("ix_sign_in_request_expires_at", "expires_at"),
)

# The sign-in rate limits' counters while Valkey does not answer (authentication.md, "Rate
# limits"); a counter is removed once its window has passed.
rate_limit_counter = Table(
    "rate_limit_counter",
    metadata,
    Column("name", Text, primary_key=True),
    Column("count", Integer, nullable=False),
    timestamp("expires_at", nullable=False),
    CheckConstraint("count > 0", name="count"),
    Index("ix_rate_limit_counter_expires_at", "expires_at"),
)

workspace = Table(
    "workspace",
    metadata,
    uuid_pk(),
    Column("name", Text, nullable=False),
    Column("is_personal", Boolean, nullable=False, server_default="false"),
    Column("quotas", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    Column("description", Text, nullable=False, server_default=""),
    # Grows with every change; the ETag is W/"<version>" (#57).
    Column("version", Integer, nullable=False, server_default="1"),
    CheckConstraint("version > 0", name="version"),
)

idempotency_key = Table(
    "idempotency_key",
    metadata,
    Column(
        "user_id", UUID(as_uuid=True), ForeignKey("user.id", ondelete="CASCADE"), primary_key=True
    ),
    Column("key", Text, primary_key=True),
    # The method, path and body the key was first used with.
    Column("request_digest", Text, nullable=False),
    # The first answer; empty while that request runs.
    Column("status", Integer),
    Column("body", JSONB),
    Column("headers", JSONB),
    timestamp("expires_at", nullable=False),
    Index("ix_idempotency_key_expires_at", "expires_at"),
)

platform_setting = Table(
    "platform_setting",
    metadata,
    Column("name", Text, primary_key=True),
    Column("value", JSONB, nullable=False),
    timestamp("updated_at", nullable=False),
)

api_token = Table(
    "api_token",
    metadata,
    uuid_pk(),
    fk("user_id", "user.id"),
    Column("name", Text, nullable=False),
    Column("token_hash", LargeBinary, nullable=False, unique=True),
    Column("scopes", ARRAY(Text), nullable=False),
    fk("workspace_id", "workspace.id", nullable=True),
    Column("allowed_range", CIDR),
    timestamp("created_at", nullable=False, now=True),
    timestamp("expires_at", nullable=False),
    timestamp("last_used_at"),
    timestamp("revoked_at"),
    CheckConstraint(
        "cardinality(scopes) > 0 AND scopes <@ ARRAY['read', 'write', 'run', 'admin']::text[]",
        name="scopes",
    ),
    CheckConstraint("octet_length(token_hash) = 32", name="token_hash"),
    CheckConstraint("expires_at <= created_at + interval '1 year'", name="lifetime"),
    Index("ix_api_token_user_id", "user_id"),
)

workspace_member = Table(
    "workspace_member",
    metadata,
    fk("workspace_id", "workspace.id"),
    Column("principal_id", UUID(as_uuid=True), nullable=False),
    Column("principal_type", Text, nullable=False),
    Column("role", Text, nullable=False),
    PrimaryKeyConstraint("workspace_id", "principal_id"),
    CheckConstraint(one_of("principal_type", ("user", "group")), name="principal_type"),
    CheckConstraint(one_of("role", ROLES), name="role"),
    Index("ix_workspace_member_principal_id", "principal_id"),
)

folder = Table(
    "folder",
    metadata,
    uuid_pk(),
    fk("workspace_id", "workspace.id"),
    Column("parent_id", UUID(as_uuid=True)),
    Column("name", Text, nullable=False),
    timestamp("deleted_at"),
    # Grows with every change to the folder or its grants; the ETag is W/"<version>" (#63).
    Column("version", Integer, nullable=False, server_default="1"),
    CheckConstraint("version > 0", name="version"),
    # The target of the composite keys below: a parent or a folder in the same workspace.
    UniqueConstraint("workspace_id", "id", name="uq_folder_workspace_id_id"),
    ForeignKeyConstraint(
        ["workspace_id", "parent_id"],
        ["folder.workspace_id", "folder.id"],
        name="fk_folder_parent",
        ondelete="CASCADE",
    ),
    UniqueConstraint(
        "workspace_id",
        "parent_id",
        "name",
        postgresql_nulls_not_distinct=True,
        name="uq_folder_workspace_id_parent_id_name",
    ),
    Index("ix_folder_parent_id", "parent_id"),
)

object_ = Table(
    "object",
    metadata,
    uuid_pk(),
    fk("workspace_id", "workspace.id"),
    Column("folder_id", UUID(as_uuid=True)),
    Column("type", Text, nullable=False),
    Column("name", Text, nullable=False),
    Column("description", Text, nullable=False, server_default=""),
    fk("owner_id", "user.id", cascade=False),
    Column("tags", ARRAY(Text), nullable=False, server_default=text("'{}'::text[]")),
    timestamp("deleted_at"),
    Column("search", TSVECTOR),
    # Grows with every change to the object's metadata or grants (#63).
    Column("version", Integer, nullable=False, server_default="1"),
    timestamp("created_at", nullable=False, now=True),
    timestamp("updated_at", nullable=False, now=True),
    CheckConstraint("version > 0", name="version"),
    CheckConstraint(one_of("type", OBJECT_TYPES), name="type"),
    ForeignKeyConstraint(
        ["workspace_id", "folder_id"],
        ["folder.workspace_id", "folder.id"],
        name="fk_object_folder",
        ondelete="RESTRICT",
    ),
    Index("ix_object_workspace_id", "workspace_id"),
    Index("ix_object_folder_id", "folder_id"),
    Index("ix_object_owner_id", "owner_id"),
    Index("ix_object_search", "search", postgresql_using="gin"),
)

# The last visit of each user to an object: `/me/recent` (#63, decision 12).
object_visit = Table(
    "object_visit",
    metadata,
    fk("user_id", "user.id"),
    fk("object_id", "object.id"),
    timestamp("visited_at", nullable=False),
    PrimaryKeyConstraint("user_id", "object_id"),
    Index("ix_object_visit_user_id_visited_at", "user_id", "visited_at"),
)

favourite = Table(
    "favourite",
    metadata,
    fk("user_id", "user.id"),
    fk("object_id", "object.id"),
    timestamp("created_at", nullable=False),
    PrimaryKeyConstraint("user_id", "object_id"),
)

permission = Table(
    "permission",
    metadata,
    uuid_pk(),
    fk("workspace_id", "workspace.id"),
    Column("target_id", UUID(as_uuid=True), nullable=False),
    Column("target_type", Text, nullable=False),
    Column("principal_id", UUID(as_uuid=True), nullable=False),
    Column("principal_type", Text, nullable=False),
    Column("level", Text, nullable=False),
    UniqueConstraint("target_id", "principal_id", name="uq_permission_target_id_principal_id"),
    CheckConstraint(one_of("target_type", ("object", "folder")), name="target_type"),
    CheckConstraint(one_of("principal_type", ("user", "group")), name="principal_type"),
    CheckConstraint(one_of("level", LEVELS), name="level"),
    Index("ix_permission_principal_id", "principal_id"),
    Index("ix_permission_workspace_id", "workspace_id"),
)

workspace_permission = Table(
    "workspace_permission",
    metadata,
    uuid_pk(),
    fk("workspace_id", "workspace.id"),
    Column("principal_type", Text, nullable=False),
    Column("role", Text),
    Column("principal_id", UUID(as_uuid=True)),
    Column("capability", Text, nullable=False),
    Column("scope_id", UUID(as_uuid=True)),
    Column("allowed", Boolean, nullable=False),
    UniqueConstraint(
        "workspace_id",
        "principal_type",
        "role",
        "principal_id",
        "capability",
        "scope_id",
        postgresql_nulls_not_distinct=True,
        name="uq_workspace_permission_grant",
    ),
    CheckConstraint(one_of("principal_type", ("role", "user", "group")), name="principal_type"),
    CheckConstraint(
        "(principal_type = 'role' AND role IN ('administrator', 'editor', 'viewer') "
        "AND principal_id IS NULL) OR "
        "(principal_type IN ('user', 'group') AND role IS NULL AND principal_id IS NOT NULL)",
        name="principal",
    ),
    CheckConstraint(one_of("capability", CAPABILITIES), name="capability"),
)

secret = Table(
    "secret",
    metadata,
    uuid_pk(),
    fk("workspace_id", "workspace.id"),
    Column("name", Text, nullable=False),
    Column("value_enc", LargeBinary, nullable=False),
    timestamp("created_at", nullable=False, now=True),
    timestamp("updated_at", nullable=False, now=True),
    UniqueConstraint("workspace_id", "name", name="uq_secret_workspace_id_name"),
)


# secrets-and-crypto.md, "Key hierarchy": the platform key and each workspace's key, wrapped by
# the master key. Deleting a workspace deletes its keys, so its secrets become unrecoverable.
encryption_key = Table(
    "encryption_key",
    metadata,
    Column("key_id", UUID(as_uuid=True), nullable=False),
    Column("version", Integer, nullable=False),
    fk("workspace_id", "workspace.id", nullable=True),
    Column("master_key_id", Text, nullable=False),
    Column("wrapped", LargeBinary, nullable=False),
    timestamp("created_at", nullable=False, now=True),
    timestamp("retired_at"),
    PrimaryKeyConstraint("key_id", "version"),
    UniqueConstraint(
        "workspace_id",
        "version",
        postgresql_nulls_not_distinct=True,
        name="uq_encryption_key_workspace_id_version",
    ),
    CheckConstraint("version >= 1", name="version"),
    CheckConstraint("master_key_id ~ '^[0-9a-f]{32}$'", name="master_key_id"),
)


# audit.md, "Entry format": append-only; the services' role may insert and read, never change.
audit_event = Table(
    "audit_event",
    metadata,
    Column("seq", BigInteger, primary_key=True, autoincrement=False),
    timestamp("time", nullable=False),
    Column("actor_id", UUID(as_uuid=True)),
    Column("actor_type", Text, nullable=False),
    Column("on_behalf_of", UUID(as_uuid=True)),
    Column("auth", Text, nullable=False),
    Column("auth_token_id", UUID(as_uuid=True)),
    Column("source_addr", INET),
    Column("event", Text, nullable=False),
    Column("workspace_id", UUID(as_uuid=True)),
    Column("object_type", Text),
    Column("object_id", UUID(as_uuid=True)),
    Column("outcome", Text, nullable=False),
    Column("correlation_id", Text),
    Column("details", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    Column("prev_hash", LargeBinary, nullable=False),
    Column("hash", LargeBinary, nullable=False),
    CheckConstraint(
        one_of("actor_type", ("user", "system", "scheduler", "operator")), name="actor_type"
    ),
    CheckConstraint(
        one_of("auth", ("session", "api_token", "sandbox_token", "service")), name="auth"
    ),
    CheckConstraint(one_of("outcome", ("success", "denied", "error")), name="outcome"),
    Index("ix_audit_event_time", "time"),
    Index("ix_audit_event_workspace_id", "workspace_id"),
    Index("ix_audit_event_actor_id", "actor_id"),
)

# audit.md, "Tamper evidence": the last sequence number and hash, authenticated with the audit
# checkpoint key, which is outside the database.
audit_checkpoint = Table(
    "audit_checkpoint",
    metadata,
    Column("seq", BigInteger, primary_key=True, autoincrement=False),
    Column("hash", LargeBinary, nullable=False),
    timestamp("time", nullable=False),
    Column("key_id", Text, nullable=False),
    Column("mac", LargeBinary, nullable=False),
)


# --- Documents and the sync service (data-model.md, "Metadata schema - document sync"; #158) ---

# The editable content of an object (data-model.md, "Metadata schema - data and documents"). The
# kinds are those `datalab_core.kinds()` lists, so no constraint lists them here. A document goes
# with its object.
document = Table(
    "document",
    metadata,
    Column("id", UUID(as_uuid=True), ForeignKey("object.id", ondelete="CASCADE"), primary_key=True),
    fk("workspace_id", "workspace.id"),
    Column("kind", Text, nullable=False),
    Column("schema_version", Integer, nullable=False),
    # The compacted state; the updates after `snapshot_seq` are in `doc_update`.
    Column("snapshot", LargeBinary, nullable=False),
    Column("snapshot_seq", BigInteger, nullable=False, server_default="0"),
    # The version viewers and dependent documents read (FR-VER-003); none before the first
    # publication.
    Column(
        "published_version_id",
        UUID(as_uuid=True),
        ForeignKey("doc_version.id", ondelete="SET NULL", use_alter=True),
    ),
    Index("ix_document_workspace_id", "workspace_id"),
)

# The history of a document (FR-VER-001): cut by the sync service as `automatic`, written by the
# API service as `named` (a name, or a publication). A row never changes (migration 0012).
doc_version = Table(
    "doc_version",
    metadata,
    uuid_pk(),
    fk("document_id", "document.id"),
    fk("workspace_id", "workspace.id"),
    Column("number", Integer, nullable=False),
    Column("state", LargeBinary, nullable=False),
    Column("materialised", LargeBinary, nullable=False),
    Column("covered_seq", BigInteger, nullable=False),
    Column(
        "authors", ARRAY(UUID(as_uuid=True)), nullable=False, server_default=text("'{}'::uuid[]")
    ),
    Column("kind", Text, nullable=False),
    Column("name", Text),
    Column("is_published", Boolean, nullable=False, server_default="false"),
    timestamp("at", nullable=False, now=True),
    CheckConstraint(one_of("kind", ("automatic", "named")), name="kind"),
    CheckConstraint("number > 0", name="number"),
    UniqueConstraint("document_id", "number", name="uq_doc_version_document_number"),
    Index("ix_doc_version_workspace_id", "workspace_id"),
)

# A change to a draft, or a notice for the editors, for the sync service to handle (#172, decisions
# 2 and 10; migration 0013). The API service inserts it; the sync service answers it in place.
doc_command = Table(
    "doc_command",
    metadata,
    uuid_pk(),
    fk("document_id", "document.id"),
    fk("workspace_id", "workspace.id"),
    Column("kind", Text, nullable=False),
    Column("version_number", Integer, nullable=False),
    Column("requested_by", UUID(as_uuid=True), ForeignKey("user.id", ondelete="SET NULL")),
    Column("status", Text, nullable=False, server_default="pending"),
    Column("applied_seq", BigInteger),
    Column("result_version", Integer),
    Column("reason", Text),
    timestamp("created_at", nullable=False, now=True),
    timestamp("handled_at"),
    CheckConstraint(one_of("kind", ("restore", "discard", "announce")), name="kind"),
    CheckConstraint(one_of("status", ("pending", "done", "failed")), name="status"),
    CheckConstraint("version_number > 0", name="version_number"),
    Index("ix_doc_command_workspace_id", "workspace_id"),
    Index("ix_doc_command_document_id", "document_id"),
    Index("ix_doc_command_status_created_at", "status", "created_at"),
)

doc_update = Table(
    "doc_update",
    metadata,
    Column("seq", BigInteger, Identity(always=True), primary_key=True),
    fk("document_id", "document.id"),
    fk("workspace_id", "workspace.id"),
    Column("update", LargeBinary, nullable=False),
    Column("user_id", UUID(as_uuid=True), ForeignKey("user.id", ondelete="SET NULL")),
    timestamp("at", nullable=False, now=True),
    Index("ix_doc_update_document_id_seq", "document_id", "seq"),
    Index("ix_doc_update_workspace_id", "workspace_id"),
)

# A connection to the sync service. Rows have no foreign key: a session whose document, user or
# access is gone must stay to be found and closed (#158, decision 3).
doc_session = Table(
    "doc_session",
    metadata,
    uuid_pk(),
    Column("document_id", UUID(as_uuid=True), nullable=False),
    Column("user_id", UUID(as_uuid=True), nullable=False),
    Column("access", Text, nullable=False),
    timestamp("opened_at", nullable=False),
    CheckConstraint(one_of("access", ("read", "write")), name="access"),
    Index("ix_doc_session_document_id", "document_id"),
)

# The public keys that verify document tokens, written by the API service (#158, decision 1).
token_key = Table(
    "token_key",
    metadata,
    Column("kid", Text, primary_key=True),
    Column("public_key", LargeBinary, nullable=False),
    timestamp("created_at", nullable=False, now=True),
    CheckConstraint("octet_length(public_key) = 32", name="public_key"),
)

# What the sync service reports for the audit log; the API service moves it into the chain
# (#158, decision 5).
audit_inbox = Table(
    "audit_inbox",
    metadata,
    uuid_pk(),
    Column("event", Text, nullable=False),
    Column("details", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    timestamp("at", nullable=False, now=True),
    CheckConstraint(one_of("event", ("document.token_refused",)), name="event"),
)

# The type row of an object of type `dataset` (data-model.md): the version readers see, and the
# settings the dataset API fills (WP-M2-17). Migration 0014.
dataset = Table(
    "dataset",
    metadata,
    Column("id", UUID(as_uuid=True), ForeignKey("object.id", ondelete="CASCADE"), primary_key=True),
    Column("recipe_doc_id", UUID(as_uuid=True), ForeignKey("document.id", ondelete="SET NULL")),
    Column("storage", Text, nullable=False, server_default="extract"),
    Column(
        "current_version_id",
        UUID(as_uuid=True),
        ForeignKey("dataset_version.id", use_alter=True, name="fk_dataset_current_version_id"),
    ),
    Column("rls_enabled", Boolean, nullable=False, server_default="false"),
    Column("access_through_documents", Boolean, nullable=False, server_default="false"),
    Column("derived_from_secured", Boolean, nullable=False, server_default="false"),
    Column("incremental", JSONB),
    CheckConstraint(one_of("storage", ("extract", "live")), name="storage"),
)

# One immutable Parquet version of a dataset (query-engine.md, "Extracts"). Inserted with the
# switch of `dataset.current_version_id` in one transaction; only `pinned` and `expires_at`
# change afterwards, and a row is removed by retention or purge.
dataset_version = Table(
    "dataset_version",
    metadata,
    uuid_pk(),
    fk("dataset_id", "dataset.id"),
    Column("number", Integer, nullable=False),
    Column("path", Text, nullable=False),
    Column("row_count", BigInteger, nullable=False),
    Column("bytes", BigInteger, nullable=False),
    Column("schema", JSONB, nullable=False),
    Column("statistics", JSONB, nullable=False),
    # A version a machine learning run uses (FR-PREP-067): retention never removes it.
    Column("pinned", Boolean, nullable=False, server_default="false"),
    timestamp("created_at", nullable=False, now=True),
    # Set when a newer version replaces this one; null while it is current or pinned.
    timestamp("expires_at"),
    CheckConstraint("number > 0", name="number"),
    CheckConstraint("row_count >= 0 AND bytes >= 0", name="size"),
    CheckConstraint("NOT pinned OR expires_at IS NULL", name="pinned_no_expiry"),
    UniqueConstraint("dataset_id", "number", name="uq_dataset_version_dataset_number"),
)

# The type row of an object of type `connection` (data-model.md; WP-M2-04; FR-PREP-004, -006).
# `settings` holds no credential: the user and password are sealed in `credentials_enc` by the
# secrets envelope of the workspace, under this row's identifier. Migration 0016.
connection = Table(
    "connection",
    metadata,
    Column("id", UUID(as_uuid=True), ForeignKey("object.id", ondelete="CASCADE"), primary_key=True),
    fk("workspace_id", "workspace.id"),
    Column("driver", Text, nullable=False),
    Column("settings", JSONB, nullable=False),
    Column("credentials_enc", LargeBinary, nullable=False),
    Index("ix_connection_workspace_id", "workspace_id"),
)

# A file a user uploads, to be parsed in a sandbox into Parquet (WP-M2-03; FR-PREP-001). The raw
# file and the parsed one are in the file storage (`uploads/{workspace}/{id}/`); this row holds
# what the API needs to serve them: who uploaded it, how far it is, and the columns of its last
# parse (names and types, never a value), which "replace a file" compares. Migration 0015.
UPLOAD_STATES: Final = ("receiving", "complete", "parsed")
upload = Table(
    "upload",
    metadata,
    uuid_pk(),
    fk("workspace_id", "workspace.id"),
    fk("uploader_id", "user.id"),
    Column("filename", Text, nullable=False),
    Column("size_bytes", BigInteger, nullable=False),
    Column("part_bytes", Integer, nullable=False),
    Column("state", Text, nullable=False, server_default="receiving"),
    Column("columns", JSONB),
    Column("row_count", BigInteger),
    Column("parsed_bytes", BigInteger),
    Column("replaced_by", UUID(as_uuid=True), ForeignKey("upload.id", ondelete="SET NULL")),
    timestamp("created_at", nullable=False, now=True),
    timestamp("updated_at", nullable=False, now=True),
    CheckConstraint(one_of("state", UPLOAD_STATES), name="state"),
    CheckConstraint("size_bytes >= 0 AND part_bytes > 0", name="size"),
    Index("ix_upload_workspace_id", "workspace_id"),
    Index("ix_upload_uploader_id", "uploader_id"),
)
