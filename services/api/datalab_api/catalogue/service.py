# SPDX-License-Identifier: AGPL-3.0-or-later
"""The catalogue module's surface for the rest of the API service (repository.md, "Module
boundaries")."""

from datalab_api.catalogue.workspaces import router as workspace_router

__all__ = ["workspace_router"]
