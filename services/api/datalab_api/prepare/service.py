# SPDX-License-Identifier: AGPL-3.0-or-later
"""The prepare module's surface for the rest of the API service (repository.md, "Module
boundaries")."""

from fastapi import APIRouter

from datalab_api.prepare import connections, step_code, step_types
from datalab_api.prepare.code_step import (
    CodeCrashedError,
    CodeLimitError,
    CodeRunner,
    CodeUnavailableError,
    SandboxedPython,
)
from datalab_api.prepare.parsing import (
    ParserCrashedError,
    ParserLimitError,
    ParserUnavailableError,
    Runner,
)
from datalab_api.prepare.routes import router as upload_router
from datalab_api.prepare.step_types import require_valid_step

# Uploads, connections and the connector types: one router for the application to include.
router = APIRouter()
router.include_router(upload_router)
router.include_router(connections.router)
router.include_router(connections.types_router)
router.include_router(step_types.router)
router.include_router(step_code.router)

__all__ = [
    "CodeCrashedError",
    "CodeLimitError",
    "CodeRunner",
    "CodeUnavailableError",
    "ParserCrashedError",
    "ParserLimitError",
    "ParserUnavailableError",
    "Runner",
    "SandboxedPython",
    "require_valid_step",
    "router",
]
