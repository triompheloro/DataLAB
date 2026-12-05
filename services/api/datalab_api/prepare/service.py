# SPDX-License-Identifier: AGPL-3.0-or-later
"""The prepare module's surface for the rest of the API service (repository.md, "Module
boundaries")."""

from fastapi import APIRouter

from datalab_api.prepare import connections
from datalab_api.prepare.parsing import (
    ParserCrashedError,
    ParserLimitError,
    ParserUnavailableError,
    Runner,
)
from datalab_api.prepare.routes import router as upload_router

# Uploads, connections and the connector types: one router for the application to include.
router = APIRouter()
router.include_router(upload_router)
router.include_router(connections.router)
router.include_router(connections.types_router)

__all__ = [
    "ParserCrashedError",
    "ParserLimitError",
    "ParserUnavailableError",
    "Runner",
    "router",
]
