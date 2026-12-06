# SPDX-License-Identifier: AGPL-3.0-or-later
"""The text of a user's SQL before it is parsed: the characters it may hold, and the names of
the inputs of a code step (`{input}`, `{name}`) replaced by identifiers nobody can guess.

One pass over the text knows what is inside a string, a quoted name or a comment: a brace there is
text and stays text. Outside them only letters, digits, marks and ASCII are allowed, so that no
look-alike of a quote, a semicolon or a space can reach the parser, and no invisible or direction
changing character is allowed anywhere."""

import re
import unicodedata
from collections.abc import Mapping
from typing import Final

MAX_CHARS: Final = 100_000
PLACEHOLDER: Final = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
# Control, format (zero width, direction, byte order mark), surrogate, private use, unassigned
# and line or paragraph separators: never, in a comment or a string either.
_NEVER: Final = frozenset({"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"})
_SPACES: Final = "\t\n\r"
_ALLOWED_OUTSIDE: Final = frozenset({"L", "M", "N"})
_CLOSERS: Final = {"string": "'", "name": '"'}


class TextRefusedError(Exception):
    """The text holds a character that is not allowed (`reason` is a code of the guard)."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class UnknownInputError(Exception):
    """A `{name}` that is not an input of the step."""


def _check(char: str, *, quoted: bool) -> None:
    category = unicodedata.category(char)
    if char in _SPACES:
        return
    if category in _NEVER:
        raise TextRefusedError("sql_forbidden_characters")
    if not quoted and ord(char) > 127 and category[0] not in _ALLOWED_OUTSIDE:
        raise TextRefusedError("sql_forbidden_characters")


def scan(text: str, inputs: Mapping[str, str] | None = None) -> str:
    """The text checked, with `{name}` replaced outside strings, names and comments by the
    identifier `inputs[name]`. Raises TextRefusedError or UnknownInputError."""
    out: list[str] = []
    state = "code"
    index = 0
    while index < len(text):
        char = text[index]
        pair = text[index : index + 2]
        if state == "code":
            if pair in ("--", "/*"):
                state = "line" if pair == "--" else "block"
                out.append(pair)
                index += 2
                continue
            if char == "{" and inputs is not None and (found := PLACEHOLDER.match(text, index)):
                if found[1] not in inputs:
                    raise UnknownInputError(found[1])
                out.append(inputs[found[1]])
                index = found.end()
                continue
            _check(char, quoted=char in "'\"")
            state = {"'": "string", '"': "name"}.get(char, "code")
        else:
            _check(char, quoted=True)
            if state == "block" and pair == "*/":
                state = "code"
                out.append(pair)
                index += 2
                continue
            if char == _CLOSERS.get(state) or (state == "line" and char == "\n"):
                # A doubled quote is a quote in the text: the next turn opens the string again.
                state = "code"
        out.append(char)
        index += 1
    return "".join(out)
