# SPDX-License-Identifier: AGPL-3.0-or-later
"""The quoting helper for SQL identifiers (NFR-SEC-008).

Values are never put into SQL text: they are bound parameters. An identifier that cannot be a
parameter (a schema or table name chosen at run time) goes through `quote_identifier`, the only
form of interpolation the SQL lint (`tools/lint/sql_strings.py`) accepts.
"""

import re

# PostgreSQL truncates identifiers longer than 63 bytes; a longer one is refused instead.
MAX_IDENTIFIER_BYTES = 63
CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def quote_identifier(name: str) -> str:
    """Return `name` as a quoted PostgreSQL identifier, safe to place in SQL text."""
    if not name or len(name.encode("utf-8")) > MAX_IDENTIFIER_BYTES or CONTROL.search(name):
        raise ValueError("an identifier is 1 to 63 bytes without control characters")
    return '"' + name.replace('"', '""') + '"'
