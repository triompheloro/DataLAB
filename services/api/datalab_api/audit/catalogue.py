# SPDX-License-Identifier: AGPL-3.0-or-later
"""The audit event catalogue of audit.md, as data (FR-WS-050).

Each event lists the detail fields it may carry. Writing another event, or another field, is an
error: a work package that needs a field adds it here, in review. Values are identifiers, counts,
durations and names from a fixed vocabulary (FR-WS-051): the writer refuses anything else.
"""

from typing import Final

# Fields several events share.
_TARGET: Final = frozenset({"target_id", "target_type"})
_PRINCIPAL: Final = frozenset({"principal_id", "principal_type"})
_REASON: Final = frozenset({"reason"})
_WINDOW: Final = frozenset({"window_start", "query_count", "row_count"})


def _events(*names: str, fields: frozenset[str] = frozenset()) -> dict[str, frozenset[str]]:
    return dict.fromkeys(names, fields)


EVENTS: Final[dict[str, frozenset[str]]] = {
    # Authentication
    **_events("auth.sign_in", fields=frozenset({"method", "two_factor", "session_id"})),
    **_events("auth.sign_in_failed", fields=frozenset({"method", "reason"})),
    **_events("auth.sign_out", fields=frozenset({"session_id"})),
    **_events("auth.locked", fields=frozenset({"failure_count", "duration_seconds"})),
    **_events("auth.two_factor_changed", fields=frozenset({"enabled"})),
    **_events("auth.password_reset", fields=frozenset({"method"})),
    **_events("auth.session_revoked", fields=frozenset({"session_id", "reason", "session_count"})),
    **_events("auth.token_created", fields=frozenset({"token_id", "scopes", "expires_in_days"})),
    **_events("auth.token_revoked", fields=frozenset({"token_id"})),
    **_events("auth.token_rejected", fields=frozenset({"token_id", "reason"})),
    # Users and groups
    **_events("user.invited", "user.created", fields=frozenset({"user_id", "origin"})),
    **_events(
        "user.deactivated", "user.reactivated", "user.deleted", fields=frozenset({"user_id"})
    ),
    **_events("user.attribute_changed", fields=frozenset({"user_id", "attribute", "source"})),
    **_events("group.created", "group.deleted", fields=frozenset({"group_id", "origin"})),
    **_events(
        "group.member_added", "group.member_removed", fields=frozenset({"group_id", "user_id"})
    ),
    **_events("user.platform_admin_changed", fields=frozenset({"user_id", "enabled"})),
    # Workspaces
    **_events("workspace.created", "workspace.deleted", fields=frozenset({"is_personal"})),
    **_events(
        "workspace.member_added",
        "workspace.member_removed",
        "workspace.role_changed",
        fields=_PRINCIPAL | {"role", "previous_role"},
    ),
    **_events(
        "workspace.capability_changed",
        fields=_PRINCIPAL | {"role", "capability", "scope_id", "allowed"},
    ),
    **_events("workspace.quota_changed", fields=frozenset({"quota"})),
    **_events("workspace.admin_taken", fields=_REASON),
    **_events(
        "workspace.exported", "workspace.imported", fields=frozenset({"object_count", "job_id"})
    ),
    # Permissions
    **_events("permission.granted", "permission.revoked", fields=_TARGET | _PRINCIPAL | {"level"}),
    **_events("object.restricted_changed", fields=frozenset({"restricted"})),
    **_events("object.shared_outside", fields=_PRINCIPAL | {"level"}),
    **_events("object.owner_changed", fields=frozenset({"previous_owner_id", "owner_id"})),
    **_events("admin.view_as_started", "admin.view_as_ended", fields=frozenset({"viewed_user_id"})),
    # Objects
    **_events(
        "object.created",
        "object.renamed",
        "object.deleted",
        "object.restored",
        "object.purged",
        fields=frozenset({"folder_id"}),
    ),
    **_events("object.moved", fields=frozenset({"folder_id", "previous_folder_id"})),
    # The names of the changed fields, never their values (#63, decision 13).
    **_events("object.details_changed", fields=frozenset({"fields"})),
    **_events("object.published", "object.version_restored", fields=frozenset({"version"})),
    **_events("object.opened", fields=frozenset({"day"})),
    # A connection the sync service refused: the reason (a fixed vocabulary) and identifiers.
    **_events("document.token_refused", fields=frozenset({"reason", "document_id", "user_id"})),
    # Data rules
    **_events(
        "rls.rule_created",
        "rls.rule_changed",
        "rls.rule_deleted",
        fields=frozenset({"rule_id", "dataset_id"}),
    ),
    **_events("dataset.sensitive_changed", fields=frozenset({"dataset_id", "column_count"})),
    **_events(
        "dataset.access_through_documents_changed", fields=frozenset({"dataset_id", "allowed"})
    ),
    **_events(
        "dataset.version_pinned",
        "dataset.version_unpinned",
        fields=frozenset({"dataset_id", "version"}),
    ),
    **_events("dataset.derived_released", fields=frozenset({"dataset_id", "source_dataset_id"})),
    # Data access
    **_events("data.read", fields=_WINDOW | {"dataset_id"}),
    **_events("data.exported", fields=frozenset({"dataset_id", "row_count", "format", "job_id"})),
    **_events("data.denied", fields=frozenset({"dataset_id", "reason"})),
    **_events("data.written", fields=frozenset({"dataset_id", "row_count", "version"})),
    # Connections and secrets
    **_events("connection.created", "connection.changed", fields=frozenset({"connection_type"})),
    **_events("connection.used", fields=_WINDOW),
    **_events("connection.tls_verification_disabled", fields=frozenset({"connection_type"})),
    **_events(
        "secret.created",
        "secret.replaced",
        "secret.deleted",
        "secret.read",
        fields=frozenset({"secret_id"}),
    ),
    # Code
    **_events(
        "code.kernel_started",
        "code.kernel_stopped",
        fields=frozenset({"kernel_id", "environment_id", "duration_seconds"}),
    ),
    **_events("code.executed", fields=frozenset({"cell_id", "duration_seconds"})),
    **_events(
        "code.job_started", "code.job_ended", fields=frozenset({"job_id", "duration_seconds"})
    ),
    **_events("sandbox.started", fields=frozenset({"kind", "sandbox_id"})),
    **_events("sandbox.stopped", fields=frozenset({"kind", "sandbox_id", "reason"})),
    **_events("environment.built", fields=frozenset({"environment_id", "package_count"})),
    # Machine learning
    **_events(
        "model.registered",
        "model.deleted",
        "model.downloaded",
        fields=frozenset({"model_id", "version"}),
    ),
    **_events("model.stage_changed", fields=frozenset({"model_id", "version", "stage"})),
    **_events("prediction.batch_run", fields=frozenset({"model_id", "version", "row_count"})),
    # Jobs
    **_events(
        "schedule.created",
        "schedule.changed",
        "schedule.deleted",
        fields=frozenset({"schedule_id"}),
    ),
    **_events("schedule.suspended", fields=frozenset({"schedule_id", "reason"})),
    **_events(
        "job.run", "job.failed", fields=frozenset({"job_id", "job_type", "duration_seconds"})
    ),
    # Platform
    **_events("settings.changed", fields=frozenset({"setting"})),
    **_events("auth_settings.changed", fields=frozenset({"setting"})),
    # The destinations added and removed, as `purpose:host`, never their ports (#70, decision 11).
    **_events(
        "egress.allow_list_changed",
        fields=frozenset({"entry_count", "added", "removed", "omitted_count"}),
    ),
    **_events("key.rotated", fields=frozenset({"key", "key_id", "step", "key_count"})),
    **_events("audit.exported", fields=frozenset({"entry_count", "format"})),
    **_events("audit.retention_applied", fields=frozenset({"first_seq", "last_seq"})),
    **_events(
        "audit.verified",
        "audit.reanchored",
        fields=frozenset({"entry_count", "checkpoint_count", "first_broken_seq"}),
    ),
    **_events(
        "backup.completed", "restore.completed", "upgrade.completed", fields=frozenset({"version"})
    ),
    **_events("operator.admin_reset", fields=frozenset({"user_id"})),
    # Privacy
    **_events(
        "privacy.export_requested",
        "privacy.deletion_requested",
        "privacy.deletion_completed",
        fields=frozenset({"user_id"}),
    ),
}
