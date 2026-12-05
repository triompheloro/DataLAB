# SPDX-License-Identifier: AGPL-3.0-or-later
"""The catalogue module's surface for the rest of the API service (repository.md, "Module
boundaries")."""

from datalab_api.catalogue.access import require
from datalab_api.catalogue.bin import object_router as bin_object_router
from datalab_api.catalogue.bin import purge_expired, purge_periodically
from datalab_api.catalogue.bin import workspace_router as bin_workspace_router
from datalab_api.catalogue.folders import router as folder_router
from datalab_api.catalogue.grants import folder_router as folder_grant_router
from datalab_api.catalogue.grants import object_router as object_grant_router
from datalab_api.catalogue.home import router as home_router
from datalab_api.catalogue.live import publish as publish_events
from datalab_api.catalogue.members import router as member_router
from datalab_api.catalogue.objects import create_object
from datalab_api.catalogue.objects import router as object_router
from datalab_api.catalogue.paging import (
    DEFAULT_LIMIT,
    Cursor,
    Limit,
    decode_cursor,
    encode_cursor,
)
from datalab_api.catalogue.registry import Registry, TypeBehaviour
from datalab_api.catalogue.search import router as search_router
from datalab_api.catalogue.secrets import router as secret_router
from datalab_api.catalogue.versions import ExtractVersions, VersionInfo
from datalab_api.catalogue.workspaces import (
    RefusedError,
    UnknownError,
    refusals_audited,
    security,
)
from datalab_api.catalogue.workspaces import router as workspace_router

__all__ = [
    "DEFAULT_LIMIT",
    "Cursor",
    "ExtractVersions",
    "Limit",
    "RefusedError",
    "Registry",
    "TypeBehaviour",
    "UnknownError",
    "VersionInfo",
    "bin_object_router",
    "bin_workspace_router",
    "create_object",
    "decode_cursor",
    "encode_cursor",
    "folder_grant_router",
    "folder_router",
    "home_router",
    "member_router",
    "object_grant_router",
    "object_router",
    "publish_events",
    "purge_expired",
    "purge_periodically",
    "refusals_audited",
    "require",
    "search_router",
    "secret_router",
    "security",
    "workspace_router",
]
