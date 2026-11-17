# SPDX-License-Identifier: AGPL-3.0-or-later
"""Table definitions of the metadata database: identity and access (data-model.md).

Only this package defines tables (repository.md, backend rule 3). The migrations in `migrations/`
create them; a test checks that both agree with each other and with data-model.md.
"""

from typing import Final

from sqlalchemy import (
    ARRAY,
    Boolean,
    CheckConstraint,
    Column,
    ForeignKey,
    Index,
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
ROLES: Final = ("admin", "editor", "viewer")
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
    CheckConstraint(one_of("origin", ORIGINS), name="origin"),
    CheckConstraint(one_of("status", ("active", "deactivated")), name="status"),
    # Emails are unique compared case-insensitively (authentication.md).
    Index("uq_user_email_lower", func.lower(text("email")), unique=True),
)

group = Table(
    "group",
    metadata,
    uuid_pk(),
    Column("name", Text, nullable=False, unique=True),
    Column("origin", Text, nullable=False),
    CheckConstraint(one_of("origin", ORIGINS), name="origin"),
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
    Column("csrf_hash", LargeBinary, nullable=False),
    Column("auth_method", Text, nullable=False),
    Column("two_factor", Boolean, nullable=False),
    Column("address", INET),
    Column("user_agent", Text),
    timestamp("created_at", nullable=False, now=True),
    timestamp("last_activity_at", nullable=False, now=True),
    timestamp("expires_at", nullable=False),
    timestamp("revoked_at"),
    CheckConstraint(one_of("auth_method", ORIGINS), name="auth_method"),
    CheckConstraint("octet_length(token_hash) = 32", name="token_hash"),
    CheckConstraint("octet_length(csrf_hash) = 32", name="csrf_hash"),
    Index("ix_session_user_id", "user_id"),
)

workspace = Table(
    "workspace",
    metadata,
    uuid_pk(),
    Column("name", Text, nullable=False),
    Column("is_personal", Boolean, nullable=False, server_default="false"),
    Column("quotas", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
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
    fk("parent_id", "folder.id", nullable=True),
    Column("name", Text, nullable=False),
    timestamp("deleted_at"),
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
    fk("folder_id", "folder.id", nullable=True, cascade=False),
    Column("type", Text, nullable=False),
    Column("name", Text, nullable=False),
    Column("description", Text, nullable=False, server_default=""),
    fk("owner_id", "user.id", cascade=False),
    Column("tags", ARRAY(Text), nullable=False, server_default=text("'{}'::text[]")),
    timestamp("deleted_at"),
    Column("search", TSVECTOR),
    CheckConstraint(one_of("type", OBJECT_TYPES), name="type"),
    Index("ix_object_workspace_id", "workspace_id"),
    Index("ix_object_folder_id", "folder_id"),
    Index("ix_object_owner_id", "owner_id"),
    Index("ix_object_search", "search", postgresql_using="gin"),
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
        "(principal_type = 'role' AND role IN ('admin', 'editor', 'viewer') "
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
    UniqueConstraint("workspace_id", "name", name="uq_secret_workspace_id_name"),
)
