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

__all__ = ["EngineRejectedError", "check_engine_parses"]


class EngineRejectedError(Exception):
    """The text is not accepted as one SELECT statement (`reason` is a code: `sql_syntax`,
    `sql_multiple_statements`, `sql_not_a_select`, `sql_forbidden_characters`, `sql_too_large`
    or `sql_unknown_input`)."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


_LOCK: Final = threading.Lock()
_STATE: dict[str, duckdb.DuckDBPyConnection] = {}


def _connection() -> duckdb.DuckDBPyConnection:
    """One locked-down connection for the process, made when first needed. It holds no data and
    its folder is an empty one of its own."""
    if "gate" not in _STATE:
        root = Path(tempfile.mkdtemp(prefix="datalab-parse-gate-"))
        _STATE["gate"] = locked_connection(root, memory_mb=64, spill_mb=16)
    return _STATE["gate"]


def check_engine_parses(sql: str, inputs: Mapping[str, str]) -> None:
    """Return when the engine's parser accepts `sql` as exactly one SELECT, with each `{name}` of
    `inputs` replaced by the identifier it maps to; raise `EngineRejectedError` otherwise."""
    if len(sql) > MAX_CHARS:
        raise EngineRejectedError("sql_too_large")
    try:
        text = scan(sql, inputs)
    except TextRefusedError as refused:
        raise EngineRejectedError(refused.reason) from None
    except UnknownInputError:
        raise EngineRejectedError("sql_unknown_input") from None
    with _LOCK:
        try:
            statements = _connection().extract_statements(text)
        except duckdb.Error:
            raise EngineRejectedError("sql_syntax") from None
    if len(statements) != 1:
        raise EngineRejectedError("sql_multiple_statements")
    if statements[0].type != duckdb.StatementType.SELECT:
        raise EngineRejectedError("sql_not_a_select")
