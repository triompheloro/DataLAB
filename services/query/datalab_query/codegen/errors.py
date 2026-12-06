# SPDX-License-Identifier: AGPL-3.0-or-later
"""The refusal of a matcher (steps.md, "Generation and matching"): the code is not an instance of
the step type. It is the normal outcome of matching, not an error of the service."""

import re
from typing import Final

REASON_FORMAT: Final = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


class NoMatch(Exception):  # noqa: N818 - a refusal is the usual outcome of a matcher
    """The code does not match the step type. `reason` is a stable code (lower case letters,
    digits and underscores, never a piece of the code), so that a refusal carries no data and the
    interface can word it in either language; `closest_type` names another step type the code is
    an instance of, when there is one."""

    def __init__(self, reason: str, closest_type: str | None = None) -> None:
        if not REASON_FORMAT.fullmatch(reason):
            raise ValueError("a reason is a code such as unquoted_name")
        super().__init__(reason)
        self.reason = reason
        self.closest_type = closest_type


def refuse(reason: str) -> NoMatch:
    """The refusal a matcher raises: `raise refuse("unquoted_name")`."""
    return NoMatch(reason)
