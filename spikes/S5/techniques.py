# SPDX-License-Identifier: AGPL-3.0-or-later
"""The techniques under comparison."""

from typing import Any

import duckdb
import m_ast
import m_text
import m_verify
from common import SQL_TYPES, refuse, substitute
from validate import is_valid


def text_validated(step_type: str, code: str, context: dict[str, Any]) -> dict[str, Any]:
    """Normalise and compare, then refuse parameters that are not valid for the step type."""
    params = m_text.match(step_type, code, context)
    if not is_valid(step_type, params):
        raise refuse("the parameters are not valid for the step type")
    return params


ENGINE = duckdb.connect(":memory:")


def verified_and_parsed(step_type: str, code: str, context: dict[str, Any]) -> dict[str, Any]:
    """The verified tree matcher, then the engine's own parser: SQLGlot tolerates stray commas
    and some misplaced keywords, DuckDB does not. Python needs no such step (`ast` is strict)."""
    params = m_verify.match(step_type, code, context)
    if step_type in SQL_TYPES:
        try:
            ENGINE.extract_statements(substitute(code, context["inputs"]))
        except duckdb.Error as error:
            raise refuse(f"engine syntax: {type(error).__name__}") from error
    return params


TECHNIQUES = {
    "ast": m_ast.match,
    "text": m_text.match,
    "text+validate": text_validated,
    "ast+verify": m_verify.match,
    "ast+verify+parse": verified_and_parsed,
}
