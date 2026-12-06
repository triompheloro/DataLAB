# SPDX-License-Identifier: AGPL-3.0-or-later
"""The expected values of the text functions, from the rules of expression-language.md ("Text",
"Decided behaviours", "Text functions of the row context") and nothing else: Python strings
(whose characters are code points), `re`, `unicodedata` and `decimal`. No SQL, no DuckDB, no code of
the generator (WP-M2-07).

A character is a code point. An empty text argument is the empty text. A failure raises
`FailError`: `domain` for an argument outside what the function takes, `not_available` for an
item that is not there (FIND, SEARCH, TEXTBEFORE, TEXTAFTER, REGEXEXTRACT), `overflow` for a
result too large.
"""

import decimal
import re
import unicodedata
from typing import Any

from .exproracle import FailError as Fail

MAX_TEXT = 32767


def s(value: str | None) -> str:
    return "" if value is None else value


def count(value: int | None) -> int:
    return 0 if value is None else value


def simple_upper(c: str) -> str:
    """The simple (one character to one character) case mapping, as the engines give it."""
    mapped = c.upper()
    return mapped if len(mapped) == 1 else c


def simple_lower(c: str) -> str:
    mapped = c.lower()
    return mapped if len(mapped) == 1 else c


def upper(t: str | None) -> str:
    return "".join(simple_upper(c) for c in s(t))


def lower(t: str | None) -> str:
    return "".join(simple_lower(c) for c in s(t))


def proper(t: str | None) -> str:
    out, after_letter = [], False
    for c in s(t):
        out.append(simple_lower(c) if after_letter else simple_upper(c))
        after_letter = c.isalpha() or unicodedata.category(c).startswith("M")
    return "".join(out)


def trim(t: str | None) -> str:
    return " ".join(part for part in s(t).split(" ") if part)


def clean(t: str | None) -> str:
    return "".join(c for c in s(t) if ord(c) >= 32)


def left(t: str | None, n: int | None) -> str:
    n = count(n)
    if n < 0:
        raise Fail("domain")
    return s(t)[:n]


def right(t: str | None, n: int | None) -> str:
    n = count(n)
    if n < 0:
        raise Fail("domain")
    text = s(t)
    return text[len(text) - n :] if n < len(text) else text


def mid(t: str | None, start: int | None, n: int | None) -> str:
    start, n = count(start), count(n)
    if start < 1 or n < 0:
        raise Fail("domain")
    return s(t)[start - 1 : start - 1 + n]


def replace(t: str | None, start: int | None, n: int | None, new: str | None) -> str:
    start, n = count(start), count(n)
    if start < 1 or n < 0:
        raise Fail("domain")
    text = s(t)
    return text[: start - 1] + s(new) + text[start - 1 + n :]


def substitute(t: str | None, old: str | None, new: str | None, instance: int | None = None) -> str:
    text, old, new = s(t), s(old), s(new)
    if instance is not None and count(instance) < 1:
        raise Fail("domain")
    if old == "":
        return text
    if instance is None:
        return text.replace(old, new)
    parts = text.split(old)
    if len(parts) - 1 < instance:
        return text
    return old.join(parts[:instance]) + new + old.join(parts[instance:])


def find(needle: str | None, t: str | None, start: int | None = 1) -> int:
    text, start = s(t), count(start)
    if start < 1 or start > len(text):
        raise Fail("domain")
    at = text.find(s(needle), start - 1)
    if at < 0:
        raise Fail("not_available")
    return at + 1


def wildcard_regex(needle: str) -> str:
    out, i = [], 0
    while i < len(needle):
        c = needle[i]
        if c == "~" and i + 1 < len(needle) and needle[i + 1] in "*?~":
            out.append(re.escape(needle[i + 1]))
            i += 2
            continue
        out.append({"*": ".*?", "?": "."}.get(c) or re.escape(c))
        i += 1
    return "".join(out)


def search(needle: str | None, t: str | None, start: int | None = 1) -> int:
    text, start = s(t), count(start)
    if start < 1 or start > len(text):
        raise Fail("domain")
    found = re.compile(wildcard_regex(s(needle)), re.IGNORECASE | re.DOTALL).search(text, start - 1)
    if found is None:
        raise Fail("not_available")
    return found.start() + 1


def exact(a: str | None, b: str | None) -> bool:
    return s(a) == s(b)


def rept(t: str | None, n: int | None) -> str:
    n = count(n)
    if n < 0:
        raise Fail("domain")
    if len(s(t)) * n > MAX_TEXT:
        raise Fail("overflow")
    return s(t) * n


def char(code: int | None) -> str:
    code = count(code)
    if not 1 <= code <= 255:
        raise Fail("domain")
    return chr(code)


def code_of(t: str | None) -> int:
    text = s(t)
    if text == "" or ord(text[0]) > 255:
        raise Fail("domain")
    return ord(text[0])


def unichar(code: int | None) -> str:
    code = count(code)
    if not 1 <= code <= 0x10FFFF or 0xD800 <= code <= 0xDFFF:
        raise Fail("domain")
    return chr(code)


def unicode_of(t: str | None) -> int:
    text = s(t)
    if text == "":
        raise Fail("domain")
    return ord(text[0])


def textbefore(t: str | None, delimiter: str | None, instance: int | None = 1) -> str:
    return _around(t, delimiter, instance, before=True)


def textafter(t: str | None, delimiter: str | None, instance: int | None = 1) -> str:
    return _around(t, delimiter, instance, before=False)


def _around(t: str | None, delimiter: str | None, instance: int | None, before: bool) -> str:
    text, delimiter, instance = s(t), s(delimiter), count(instance)
    if delimiter == "" or instance == 0:
        raise Fail("domain")
    parts = text.split(delimiter)
    found = len(parts) - 1
    at = instance if instance > 0 else found + instance + 1
    if abs(instance) > found:
        raise Fail("not_available")
    head, tail = delimiter.join(parts[:at]), delimiter.join(parts[at:])
    return head if before else tail


def splitpart(t: str | None, delimiter: str | None, index: int | None) -> str:
    delimiter, index = s(delimiter), count(index)
    if delimiter == "" or index < 1:
        raise Fail("domain")
    parts = s(t).split(delimiter)
    return parts[index - 1] if index <= len(parts) else ""


def pad(t: str | None, length: int | None, with_: str | None, on_left: bool) -> str:
    text, length, filler = s(t), count(length), s(with_)
    if length < 0:
        raise Fail("domain")
    if length > MAX_TEXT:
        raise Fail("overflow")
    missing = length - len(text)
    if missing <= 0:
        return text
    if filler == "":
        raise Fail("domain")
    fill = (filler * (missing // len(filler) + 1))[:missing]
    return fill + text if on_left else text + fill


def contains(t: str | None, needle: str | None) -> bool:
    return s(needle) in s(t)


def fixed(n: float | int | decimal.Decimal | None, decimals: int | None, no_commas: bool) -> str:
    if isinstance(n, float):
        value = decimal.Decimal(format(n, ".14e"))  # limited to 15 significant digits
    else:
        value = decimal.Decimal(n or 0)
    places = 2 if decimals is None else decimals
    if abs(value) >= decimal.Decimal(10) ** 15:
        raise Fail("overflow")
    rounded = value.quantize(
        decimal.Decimal(1).scaleb(-places),
        rounding=decimal.ROUND_HALF_UP,
        context=decimal.Context(prec=80),
    )
    sign = "-" if rounded < 0 else ""
    return sign + format(abs(rounded), f"{'' if no_commas else ','}.{max(places, 0)}f")


def regex_extract(t: str | None, pattern: str, group: int = 0) -> str:
    found = re.search(pattern, s(t))
    if found is None:
        raise Fail("not_available")
    return found.group(group) or ""


def regex_replace(t: str | None, pattern: str, replacement: str) -> str:
    return re.sub(pattern, replacement, s(t))


def regex_test(t: str | None, pattern: str) -> bool:
    return re.search(pattern, s(t)) is not None


Row = dict[str, Any]
