# SPDX-License-Identifier: AGPL-3.0-or-later
"""The admin module's surface for the rest of the API service (repository.md, "Module
boundaries")."""

from datalab_api.admin.groups import router as group_router
from datalab_api.admin.invitations import router as invitation_router
from datalab_api.admin.users import router as user_router

__all__ = ["group_router", "invitation_router", "user_router"]
