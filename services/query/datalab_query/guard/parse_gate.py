# SPDX-License-Identifier: AGPL-3.0-or-later
"""The engine-parser gate (steps.md, "Generation and matching"; WP-M2-24; FR-CODE-005, -006).

SQLGlot accepts text that DuckDB does not run: a doubled comma, a keyword in the wrong place, and
it drops the stray token (spike S5). Code that a tree matcher reads into parameters must therefore
also be accepted by the engine's own parser before the form follows it.

The text is only parsed here: DuckDB's `extract_statements` splits and parses statements and
executes nothing, and it does so on the locked-down connection, which reads no file, reaches no
network and cannot be reconfigured. The names of the step's inputs (`{input}`) are replaced by
identifiers first, by the same pass that checks the characters of the text, as for a code step.
"""

import tempfile
import threading
from collections.abc import Mapping
from pathlib import Path
from typing import Final

import duckdb

from datalab_query.guard.connection import locked_connection
from datalab_query.guard.text import MAX_CHARS, TextRefusedError, UnknownInputError, scan

__all__ = ["MAX_COMMENTS", "EngineRejectedError", "check_engine_parses", "too_many_comments"]


class EngineRejectedError(Exception):
    """The text is not accepted as one SELECT statement (`reason` is a code: `sql_syntax`,
    `sql_multiple_statements`, `sql_not_a_select`, `sql_forbidden_characters`, `sql_too_large`
    or `sql_unknown_input`)."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


# DuckDB's parser is slow on a text with very many comments (14 s for 24,000 of them in 96 KB),
# and a person editing code does not write hundreds: more are refused before any parse.
MAX_COMMENTS: Final = 500
_FOLDER: Final = tempfile.TemporaryDirectory(prefix="datalab-parse-gate-")
_LOCAL: Final = threading.local()


def too_many_comments(sql: str) -> bool:
    """Whether the text has more comment markers than `MAX_COMMENTS` (a marker inside a string
    counts too: the check is cheap and errs on the side of refusing)."""
    return sql.count("--") + sql.count("/*") > MAX_COMMENTS


def _connection() -> duckdb.DuckDBPyConnection:
    """The locked-down connection of this thread, made when first needed: it holds no data and
    its folder is an empty one, shared and removed when the process ends. One per thread, so that
    a long text never makes another request wait."""
    found: duckdb.DuckDBPyConnection | None = getattr(_LOCAL, "gate", None)
    if found is None:
        found = locked_connection(Path(_FOLDER.name), memory_mb=64, spill_mb=16)
        _LOCAL.gate = found
    return found


def check_engine_parses(sql: str, inputs: Mapping[str, str]) -> None:
    """Return when the engine's parser accepts `sql` as exactly one SELECT, with each `{name}` of
    `inputs` replaced by the identifier it maps to; raise `EngineRejectedError` otherwise."""
    if len(sql) > MAX_CHARS or too_many_comments(sql):
        raise EngineRejectedError("sql_too_large")
    try:
        text = scan(sql, inputs)
    except TextRefusedError as refused:
        raise EngineRejectedError(refused.reason) from None
    except UnknownInputError:
        raise EngineRejectedError("sql_unknown_input") from None
    try:
        statements = _connection().extract_statements(text)
    except duckdb.Error:
        raise EngineRejectedError("sql_syntax") from None
    if len(statements) != 1:
        raise EngineRejectedError("sql_multiple_statements")
    if statements[0].type != duckdb.StatementType.SELECT:
        raise EngineRejectedError("sql_not_a_select")
