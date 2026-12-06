# SPDX-License-Identifier: AGPL-3.0-or-later
"""The step type catalogue (steps.md, "Step type definition"; resources.md, `GET /step-types`;
WP-M2-09; FR-CODE-004, NFR-MNT-007) and the validation of a step against its type.

The catalogue is what the loader found in the `steps/` directories: a directory with a valid
module is listed without another change, one that is not is left out and logged with the reason.
It is read-only and the same for everyone signed in, so it writes no audit event.
"""

import os
from pathlib import Path
from typing import Annotated, Any, Final

from datalab_common.logs import get_logger
from datalab_query.planner.steptypes import StepRegistry, load, require_valid
from fastapi import APIRouter, Depends, Request

from datalab_api.authz import service as authz
from datalab_api.catalogue import service as catalogue
from datalab_api.prepare import schemas

log = get_logger(__name__)
router = APIRouter(prefix="/api/v1/step-types", tags=["steps"])
Security = Annotated[authz.SecurityContext, Depends(catalogue.security)]
STEPS_PATH_VARIABLE: Final = "DL_STEPS_PATH"
# `steps/` of the repository, next to `services/`.
REPOSITORY_STEPS: Final = Path(__file__).resolve().parents[4] / "steps"


def registry(request: Request) -> StepRegistry:
    """The step types: those found in their directories, once, unless the application was given
    others (`app.state.step_types`) or another folder (`app.state.steps_path`)."""
    found: StepRegistry | None = getattr(request.app.state, "step_types", None)
    if found is None:
        folder = getattr(request.app.state, "steps_path", None) or Path(
            os.environ.get(STEPS_PATH_VARIABLE, REPOSITORY_STEPS)
        )
        found = load(Path(folder))
        for refusal in found.refusals:
            log.error(
                "prepare.step_type_refused",
                "A step type was not loaded",
                directory=refusal.directory,
                reason=refusal.reason,
            )
        request.app.state.step_types = found
    return found


def require_valid_step(
    catalogue_of_types: StepRegistry, step: dict[str, Any], path: str = ""
) -> dict[str, Any]:
    """The step migrated to the current version of its type, or a `ValidationFailedError` naming
    each field that breaks the schema or an invariant, in the error format. Generate, preview and
    publish call it; the server is the authority (steps.md, "Generation and matching")."""
    return require_valid(catalogue_of_types, step, path)


@router.get("", openapi_extra=authz.requires("signed in", scope="read"))
async def list_step_types(request: Request, who: Security) -> schemas.StepTypes:
    """Every step type with its parameter schema, form and titles (`FR-CODE-004`)."""
    return schemas.StepTypes(
        items=[
            schemas.StepTypeDefinition(
                type=found.definition.type,
                version=found.definition.version,
                language=found.definition.language,
                targets=list(found.definition.targets),
                category=found.definition.category,
                title=found.title,
                params_schema=found.definition.params_schema,
                form=list(found.definition.form),
                summary=found.summary,
                requirements=list(found.definition.requirements),
            )
            for found in registry(request).listed()
        ]
    )
