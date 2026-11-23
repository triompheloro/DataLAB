# SPDX-License-Identifier: AGPL-3.0-or-later
"""The admin module's surface for the rest of the API service (repository.md, "Module
boundaries")."""

from datalab_api.admin.groups import router as group_router
from datalab_api.admin.invitations import router as invitation_router
from datalab_api.admin.network import allow_list
from datalab_api.admin.network import router as network_router
from datalab_api.admin.settings import router as settings_router
from datalab_api.admin.users import router as user_router
from datalab_api.admin.workspaces import router as workspace_router

__all__ = [
    "allow_list",
    "group_router",
    "invitation_router",
    "network_router",
    "settings_router",
    "user_router",
    "workspace_router",
]
