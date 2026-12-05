# SPDX-License-Identifier: AGPL-3.0-or-later
"""Shared by the matchers: the refusal exception, placeholder handling, and the parse of SQL."""

import re
from typing import Any

import sqlglot
from sqlglot import exp

SQL_TYPES = {"rows.filter", "reshape.group", "combine.join", "reshape.pivot"}  # the SQL step types


class NoMatch(Exception):  # noqa: N818 - a refusal is the normal outcome of a matcher, not an error
    """The code is not an instance of the step type."""


def refuse(why: str) -> NoMatch:
    return NoMatch(why)


def placeholder(name: str) -> str:
    return f"__in_{name}__"


def substitute(code: str, names: list[str]) -> str:
    """Replace {name} by an identifier, outside strings, quoted names and comments.

    Another {...} outside those is left alone and makes the parse fail.
    """
    out: list[str] = []
    i, n = 0, len(code)
    while i < n:
        ch = code[i]
        if ch in "'\"":
            j = i + 1
            while j < n:
                if code[j] == ch:
                    if j + 1 < n and code[j + 1] == ch:
                        j += 2
                        continue
                    break
                j += 1
            out.append(code[i : j + 1])
            i = j + 1
        elif code.startswith("--", i):
            j = code.find("\n", i)
            j = n if j < 0 else j
            out.append(code[i:j])
            i = j
        elif code.startswith("/*", i):
            j = code.find("*/", i)
            j = n if j < 0 else j + 2
            out.append(code[i:j])
            i = j
        else:
            m = re.match(r"\{(\w+)\}", code[i:])
            if m and m.group(1) in names:
                out.append(placeholder(m.group(1)))
                i += m.end()
            else:
                out.append(ch)
                i += 1
    return "".join(out)


def parse_select(code: str, context: dict[str, Any]) -> exp.Select:
    """The single SELECT of the code, or a refusal (syntax error, several statements, no SELECT)."""
    text = substitute(code, context["inputs"])
    try:
        statements = [s for s in sqlglot.parse(text, read="duckdb") if s is not None]
    except sqlglot.errors.SqlglotError as error:
        raise refuse(f"syntax: {error}") from error
    if len(statements) != 1 or not isinstance(statements[0], exp.Select):
        raise refuse("not a single SELECT")
    return statements[0]


def only_clauses(select: exp.Select, allowed: set[str]) -> None:
    """Refuse a SELECT that has a clause the step type does not use (ORDER BY, LIMIT, HAVING...)."""
    for key, value in select.args.items():
        if key not in allowed and value:
            raise refuse(f"unexpected clause {key}")
