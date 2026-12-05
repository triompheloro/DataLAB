# SPDX-License-Identifier: AGPL-3.0-or-later
"""Column types, their detection and the conversion of cells (FR-PREP-002).

Six types: integer (64 bits), float (64 bits), boolean, date, datetime (no time zone, microseconds)
and text. A value is converted exactly or refused: nothing is rounded, cut or guessed silently.
Text that looks like a number but has a leading zero (`007`) stays text, as an identifier.
"""

import datetime
import math
import re
from typing import Final

import pyarrow as pa  # type: ignore[import-untyped]  # pyarrow ships no type stubs

from datalab_parser.errors import ParseError

TYPES: Final = ("integer", "float", "boolean", "date", "datetime", "text")
ARROW: Final = {
    "integer": pa.int64(),
    "float": pa.float64(),
    "boolean": pa.bool_(),
    "date": pa.date32(),
    "datetime": pa.timestamp("us"),
    "text": pa.string(),
}
INT64_MIN: Final = -(2**63)
INT64_MAX: Final = 2**63 - 1
INTEGER = re.compile(r"[+-]?(0|[1-9][0-9]{0,18})")
FLOAT = re.compile(r"[+-]?([0-9]+\.[0-9]*|\.[0-9]+|[0-9]+)([eE][+-]?[0-9]+)?")
LEADING_ZERO = re.compile(r"[+-]?0[0-9]")
DATE = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})")
DATETIME = re.compile(
    r"([0-9]{4})-([0-9]{2})-([0-9]{2})[T ]([0-9]{2}):([0-9]{2})(?::([0-9]{2})(?:\.([0-9]{1,6}))?)?"
)
TRUE: Final = frozenset({"true"})
FALSE: Final = frozenset({"false"})


def parse_integer(text: str) -> int | None:
    if not INTEGER.fullmatch(text):
        return None
    number = int(text)
    return number if INT64_MIN <= number <= INT64_MAX else None


EXACT_DIGITS: Final = 15
# Whole numbers up to 2**53 are exact as a float.
EXACT_INTEGER: Final = 2**53


def significant_digits(text: str) -> int:
    """The digits of a number's mantissa, leading zeros and the point not counted."""
    mantissa = re.split(r"[eE]", text, maxsplit=1)[0]
    return len(re.sub(r"[^0-9]", "", mantissa).lstrip("0"))


def parse_float(text: str) -> float | None:
    if not FLOAT.fullmatch(text) or LEADING_ZERO.match(text):
        return None
    # A number with more digits than a float holds exactly is not read as one: it would be
    # rounded, and a rounded number is a wrong number.
    if significant_digits(text) > EXACT_DIGITS:
        return None
    number = float(text)
    return number if math.isfinite(number) else None


def parse_boolean(text: str) -> bool | None:
    lowered = text.lower()
    if lowered in TRUE:
        return True
    return False if lowered in FALSE else None


def parse_date(text: str) -> datetime.date | None:
    found = DATE.fullmatch(text)
    if not found:
        return None
    try:
        return datetime.date(int(found[1]), int(found[2]), int(found[3]))
    except ValueError:
        return None


def parse_datetime(text: str) -> datetime.datetime | None:
    found = DATETIME.fullmatch(text)
    if not found:
        # A date alone is a datetime at midnight, so that a column of both is a column of datetimes.
        day = parse_date(text)
        return None if day is None else datetime.datetime.combine(day, datetime.time(0))
    micro = int((found[7] or "").ljust(6, "0") or 0)
    try:
        return datetime.datetime(
            int(found[1]),
            int(found[2]),
            int(found[3]),
            int(found[4]),
            int(found[5]),
            int(found[6] or 0),
            micro,
        )
    except ValueError:
        return None


PARSERS = {
    "integer": parse_integer,
    "float": parse_float,
    "boolean": parse_boolean,
    "date": parse_date,
    "datetime": parse_datetime,
}


def looks_typed(text: str) -> bool:
    """Whether a text cell would be read as something other than text: a header never is."""
    return any(parser(text) is not None for parser in PARSERS.values())


def text_of(value: object) -> str:
    """A typed value as text, for a column that holds several kinds or is asked to be text."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, datetime.datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, float):
        return repr(value)
    return str(value)


def convert(value: object, wanted: str, *, row: int, column: str) -> object:
    """`value` as the Python value of type `wanted`, exactly, or a ParseError at row and column.
    A text cell is converted by its text; a typed cell by what it is."""
    if value is None:
        return None
    converted = _convert(value, wanted)
    if converted is _REFUSED:
        raise ParseError("invalid_value", f"not a valid {wanted}", row=row, column=column)
    return converted


_REFUSED: Final = object()


def _convert(value: object, wanted: str) -> object:
    if wanted == "text":
        return value if isinstance(value, str) else text_of(value)
    if isinstance(value, str):
        if value == "":
            return None
        parsed = PARSERS[wanted](value)
        return _REFUSED if parsed is None else parsed
    return _convert_typed(value, wanted)


def _typed_integer(value: object) -> object:
    if isinstance(value, bool):
        return _REFUSED
    if isinstance(value, int):
        return value if INT64_MIN <= value <= INT64_MAX else _REFUSED
    if isinstance(value, float) and value.is_integer() and abs(value) < 2**63:
        return int(value)
    return _REFUSED


def _typed_float(value: object) -> object:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return _REFUSED
    if isinstance(value, int) and abs(value) > EXACT_INTEGER:
        return _REFUSED
    return float(value) if math.isfinite(float(value)) else _REFUSED


def _typed_boolean(value: object) -> object:
    return value if isinstance(value, bool) else _REFUSED


def _typed_date(value: object) -> object:
    if isinstance(value, datetime.datetime):
        return value.date() if value.time() == datetime.time(0) else _REFUSED
    return value if isinstance(value, datetime.date) else _REFUSED


def _typed_datetime(value: object) -> object:
    if isinstance(value, datetime.datetime):
        return value if value.tzinfo is None else _REFUSED
    if isinstance(value, datetime.date):
        return datetime.datetime.combine(value, datetime.time(0))
    return _REFUSED


TYPED = {
    "integer": _typed_integer,
    "float": _typed_float,
    "boolean": _typed_boolean,
    "date": _typed_date,
    "datetime": _typed_datetime,
}


def _convert_typed(value: object, wanted: str) -> object:
    return TYPED[wanted](value)


class Inferrer:
    """The type of a column, from every value seen. `texts` says whether text cells are read for
    what they contain (a delimited file) or are text (a typed source: Excel, JSON)."""

    def __init__(self, *, texts: bool) -> None:
        self.texts = texts
        self.possible = {"integer", "float", "boolean", "date", "datetime"}
        self.seen = 0
        self.kinds: set[str] = set()
        self.only_midnight = True
        # An integer a float cannot hold exactly: with a float in the column, it stays text.
        self.big_integer = False

    def add(self, value: object) -> None:
        if value is None:
            return
        self.seen += 1
        if isinstance(value, str):
            if self.texts:
                self.possible = {t for t in self.possible if PARSERS[t](value) is not None}
            else:
                self.possible.clear()
                self.kinds.add("text")
            return
        kind = self._kind(value)
        self.kinds.add(kind)
        if isinstance(value, int) and not isinstance(value, bool) and abs(value) > EXACT_INTEGER:
            self.big_integer = True
        if isinstance(value, datetime.datetime) and value.time() != datetime.time(0):
            self.only_midnight = False

    @staticmethod
    def _kind(value: object) -> str:
        if isinstance(value, bool):
            return "boolean"
        if isinstance(value, int):
            return "integer" if INT64_MIN <= value <= INT64_MAX else "text"
        if isinstance(value, float):
            return "float" if math.isfinite(value) else "text"
        if isinstance(value, datetime.datetime):
            return "datetime" if value.tzinfo is None else "text"
        if isinstance(value, datetime.date):
            return "date"
        return "text"

    def result(self) -> tuple[str, bool]:
        """The type, and whether the column mixed kinds (and became text for that)."""
        if self.texts:
            for candidate in ("integer", "float", "boolean", "date", "datetime"):
                if self.seen and candidate in self.possible:
                    return candidate, False
            return "text", False
        return self._of_kinds()

    def _of_kinds(self) -> tuple[str, bool]:
        kinds = self.kinds
        if not kinds:
            return "text", False
        if kinds == {"integer", "float"} and self.big_integer:
            return "text", True
        if kinds <= {"integer", "float"}:
            return ("integer" if kinds == {"integer"} else "float"), False
        if kinds <= {"date", "datetime"}:
            return ("date" if self.only_midnight else "datetime"), False
        if len(kinds) == 1:
            return next(iter(kinds)), False
        return "text", True
