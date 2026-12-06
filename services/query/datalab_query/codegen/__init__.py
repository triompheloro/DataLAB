# SPDX-License-Identifier: AGPL-3.0-or-later
"""Generation of code from the parameters of a step, and matching of edited code back to them
(steps.md, "Generation and matching"; WP-M2-24). `sqlkit` and `pykit` are what the generators and
matchers of the step types use; `kit` (the test kit) is what their tests use."""

from datalab_query.codegen.context import Column, Context, Input
from datalab_query.codegen.conversion import CodeEdit, apply_code_edit, reconcile_code
from datalab_query.codegen.engine import (
    UnsupportedLanguageError,
    check_parameters,
    closest_type,
    generate,
    match,
    match_with_closest,
    supports,
)
from datalab_query.codegen.errors import NoMatch, refuse

__all__ = [
    "CodeEdit",
    "Column",
    "Context",
    "Input",
    "NoMatch",
    "UnsupportedLanguageError",
    "apply_code_edit",
    "check_parameters",
    "closest_type",
    "generate",
    "match",
    "match_with_closest",
    "reconcile_code",
    "refuse",
    "supports",
]
