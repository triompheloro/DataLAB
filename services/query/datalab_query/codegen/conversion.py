# SPDX-License-Identifier: AGPL-3.0-or-later
"""The conversion flow of an edited step, on the server (steps.md, "Generation and matching",
"Edited code"; WP-M2-24; FR-CODE-005, -006).

On leaving the code editor: if the code still matches the step type, the parameters are updated
and the step keeps the text the user typed in `code` (their formatting) while it matches; if it
does not, nothing changes until the client confirms, and then the step becomes a code step that
keeps the text exactly. Returning a code step to a graphical step is not part of this release.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final

from datalab_common.errors import ValidationFailedError

from datalab_query.codegen.context import Context
from datalab_query.codegen.engine import generate, match_with_closest
from datalab_query.codegen.errors import NoMatch
from datalab_query.planner.steptypes import StepRegistry, require_valid

CODE_STEP: Final = {"sql": "code.sql", "python": "code.python"}


@dataclass(frozen=True, slots=True)
class CodeEdit:
    """What an edit of the code of a step comes to. `step` is the step after the edit: the same
    step while `needs_confirmation`, the code step once converted."""

    step: dict[str, Any]
    matched: bool
    converted: bool
    needs_confirmation: bool
    reason: str | None = None
    closest_type: str | None = None


def apply_code_edit(
    registry: StepRegistry,
    step: Mapping[str, Any],
    code: str,
    context: Context,
    *,
    language: str = "sql",
    confirm: bool = False,
) -> CodeEdit:
    """The step after its code was edited. Raises `ValidationFailedError` when the step itself is
    not valid."""
    current = require_valid(registry, step)
    definition = registry.types[current["type"]].definition
    if definition.takes_code:
        return CodeEdit(
            {**current, "code": code}, matched=False, converted=False, needs_confirmation=False
        )
    try:
        params = match_with_closest(registry, definition, code, context, language=language)
    except NoMatch as refused:
        if not confirm:
            return CodeEdit(current, False, False, True, refused.reason, refused.closest_type)
        converted = {
            **current,
            "type": CODE_STEP[language],
            "type_version": registry.types[CODE_STEP[language]].definition.version,
            "params": {},
            "code": code,
        }
        return CodeEdit(
            require_valid(registry, converted),
            False,
            True,
            False,
            refused.reason,
            refused.closest_type,
        )
    generated = generate(definition, params, context, language=language)
    kept = None if code == generated else code
    return CodeEdit({**current, "params": params, "code": kept}, True, False, False)


def reconcile_code(
    registry: StepRegistry, step: Mapping[str, Any], context: Context, *, language: str = "sql"
) -> dict[str, Any]:
    """The step with its `code` kept only while it still matches the parameters: the form was
    changed after the code was edited, and the code shown is then the generated one."""
    current = require_valid(registry, step)
    definition = registry.types[current["type"]].definition
    code = current.get("code")
    if definition.takes_code or code is None:
        return current
    try:
        params = match_with_closest(registry, definition, code, context, language=language)
    except NoMatch, ValidationFailedError:
        return {**current, "code": None}
    same = _same(params, current["params"])
    return current if same else {**current, "code": None}


def _same(left: Any, right: Any) -> bool:
    """Equal parameters; an integer is not a decimal number, a boolean is not an integer."""
    return json.dumps(left, sort_keys=True) == json.dumps(right, sort_keys=True)
