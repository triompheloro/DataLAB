# SPDX-License-Identifier: AGPL-3.0-or-later
"""Code from the parameters of a step, and parameters from edited code (steps.md, "Generation and
matching"; resources.md; WP-M2-24; FR-CODE-001 to -003, -005, -006).

- `POST /steps/generate`: the parameters are checked against the step type (the schema and its
  invariants, naming each field) and the generator of the type writes the code, the same bytes for
  the same parameters.
- `POST /steps/match`: the code is read back by the matcher of the type, the parameters are
  checked, the code generated from them is compared with the edited code by canonical form, and for
  SQL the engine's own parser must accept it. A refusal is an answer, `match: false` with a
  reason, not an error.

Both are read-only: they touch no data, no document and no table, so they write no audit event.
The code is parsed and never run, in SQL by SQLGlot and DuckDB's parser on a locked-down
connection, in Python by `ast`. The conversion of a step into a code step on confirmation is
`datalab_query.codegen.apply_code_edit`.
"""

import asyncio
from typing import Annotated, Any

from datalab_common.errors import FieldProblem, NotAuthenticatedError, ValidationFailedError
from datalab_query.codegen import (
    Column,
    Context,
    Input,
    NoMatch,
    generate,
    match_with_closest,
    supports,
)
from datalab_query.planner.steptypes import StepRegistry, StepType, check_step
from fastapi import APIRouter, Depends, Request

from datalab_api.auth import service as auth
from datalab_api.authz import service as authz
from datalab_api.prepare import schemas
from datalab_api.prepare.step_types import registry

router = APIRouter(prefix="/api/v1/steps", tags=["steps"])


async def read_security(
    context: auth.Context, caller: Annotated[auth.Caller, Depends(auth.caller("read"))]
) -> authz.SecurityContext:
    """The security context of the request. These operations are `POST` and change nothing, so a
    token with the `read` scope may call them (the default for a `POST` is `write`); a user
    deactivated since is not authenticated."""
    async with context.database.transaction() as connection:
        found = await authz.context_for(
            connection,
            user_id=caller.user_id,
            auth=caller.auth,
            token_scopes=caller.api_token.scopes if caller.api_token else None,
            token_workspace_id=caller.api_token.workspace_id if caller.api_token else None,
        )
    if found is None:
        raise NotAuthenticatedError()
    return found


Security = Annotated[authz.SecurityContext, Depends(read_security)]


def _refusal(path: str, code: str) -> ValidationFailedError:
    return ValidationFailedError(problems=(FieldProblem(path, code, code),))


def _context(found: schemas.StepCodeContext) -> Context:
    return Context(
        tuple(
            Input(item.name, tuple(Column(c.name, c.type) for c in item.columns))
            for item in found.inputs
        ),
        found.output,
    )


def _definition(types: StepRegistry, name: str, language: str) -> StepType:
    """The type, when it exists and writes code in the language."""
    found = types.get(name)
    if found is None:
        raise _refusal("/type", "unknown_step_type")
    if not supports(found.definition, language):
        raise _refusal("/language", "not_allowed")
    return found.definition


@router.post("/generate", openapi_extra=authz.requires("signed in", scope="read"))
async def generate_code(
    request: Request, who: Security, wanted: schemas.GenerateRequest
) -> schemas.GeneratedCode:
    """The code of a step for the language (`FR-CODE-001`), deterministic (`-002`) and readable
    (`-003`). A step type of an older version is migrated first."""
    types = registry(request)
    definition = _definition(types, wanted.type, wanted.language)
    step = {
        "id": "s_000000",
        "type": wanted.type,
        "type_version": wanted.type_version,
        "params": wanted.params,
    }
    migrated, problems = check_step(types, step)
    if problems:
        raise ValidationFailedError(problems=tuple(problems))
    code = await asyncio.to_thread(
        generate, definition, migrated["params"], _context(wanted.context), language=wanted.language
    )
    return schemas.GeneratedCode(code=code)


@router.post("/match", openapi_extra=authz.requires("signed in", scope="read"))
async def match_code(
    request: Request, who: Security, wanted: schemas.MatchRequest
) -> schemas.StepMatch:
    """Whether edited code still matches its step type (`FR-CODE-005`): the parameters the form
    shows, or why it does not and the type it matches instead (`-006`)."""
    types = registry(request)
    definition = _definition(types, wanted.type, wanted.language)
    context = _context(wanted.context)
    found: dict[str, Any]
    try:
        found = await asyncio.to_thread(
            match_with_closest, types, definition, wanted.code, context, language=wanted.language
        )
    except NoMatch as refused:
        return schemas.StepNotMatched(reason=refused.reason, closest_type=refused.closest_type)
    return schemas.StepMatched(params=found)
