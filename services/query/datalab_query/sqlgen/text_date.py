# SPDX-License-Identifier: AGPL-3.0-or-later
"""The text, date and time functions of the row context as engine expressions (WP-M2-07,
FR-EXPR-004). The meaning of each operation is in `planner/README.md` and
`docs/05-api/expression-language.md`; the compiler of `dl-expr` writes the plan, and this module
reads it as strictly as the plan model does: a pattern, a replacement, a format and a group are
values written in the plan, checked here again, and never become text of a query.

A character is a code point. An empty text argument is the empty text; an empty number is 0 (the
rule of arithmetic); an empty date or time gives an empty result and no failure. Every operation
of a plan reads its operands from the stage columns, so none of them is copied.
"""

import datetime
import functools
import json
import threading
from collections.abc import Callable
from typing import Any, Final

import duckdb
from datalab_common.errors import ValidationFailedError
from duckdb import CoalesceOperator, ConstantExpression, Expression

from datalab_query.planner.plan import Call, Literal
from datalab_query.sqlgen import zones
from datalab_query.sqlgen.kit import (
    _NULL,
    _TRUE,
    DOMAIN,
    INVALID_CONVERSION,
    NOT_AVAILABLE,
    OVERFLOW,
    Own,
    Plain,
    _case,
    _const,
    _Context,
    _fn,
    _need_now,
    _num,
    _or,
    _Val,
    _yes,
)

# The longest result of REPT, PADLEFT and PADRIGHT: the limit of a cell of Excel.
MAX_TEXT: Final = 32767
# The longest needle a search with wildcards turns into a pattern of the engine.
MAX_WILDCARD: Final = 1000

# The most tokens and literals of a date format.
MAX_ITEMS: Final = 200

DATE_MIN_DAYS: Final = -719162  # 0001-01-01 as days from 1970-01-01
DATE_MAX_DAYS: Final = 2932896  # 9999-12-31

__all__ = ["PLAIN"]


# --- Reading the plan --------------------------------------------------------------------------


def _literal(call: Call, index: int, what: str) -> Any:
    """The value written in the plan at an operand that must be a literal."""
    node = call.args[index]
    if not isinstance(node, Literal):
        raise ValidationFailedError(f"{call.op} needs {what} written in the plan")
    return node.value


def _is_omitted(call: Call, index: int) -> bool:
    node = call.args[index]
    return isinstance(node, Literal) and node.value is None


def _text(value: _Val) -> Expression:
    """A text operand: empty is the empty text."""
    return CoalesceOperator(value.v, _const(""))


def _int(value: _Val) -> Expression:
    return _num(value.v, "integer")


def _big(value: Expression) -> Expression:
    return value.cast("HUGEINT")


# --- Text --------------------------------------------------------------------------------------


def _len(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    return _fn("length", _text(args[0])), []


def _left(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    n = _int(args[1])
    return _fn("dl_left", _text(args[0]), n), [(DOMAIN, n < 0)]


def _right(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    n = _int(args[1])
    return _fn("dl_right", _text(args[0]), n), [(DOMAIN, n < 0)]


def _mid(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    start, n = _int(args[1]), _int(args[2])
    return _fn("dl_mid", _text(args[0]), start, n), [(DOMAIN, _or(start < 1, n < 0))]


def _by_name(name: str) -> Plain:
    def build(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
        return _fn(name, _text(args[0])), []

    return build


def _too_long(size: Expression) -> Own:
    """A result of more than 32,767 characters is an overflow: the size is computed first, so that
    the text is never built (the value of a failed call is not evaluated)."""
    return [(OVERFLOW, size > MAX_TEXT)]


def _concat_all(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    texts = [_text(a) for a in args]
    size = _fn("length", texts[0])
    for text in texts[1:]:
        size = size + _fn("length", text)
    return _fn("concat", *texts), _too_long(size)


def _substitute(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    text, old, new = (_text(a) for a in args[:3])
    length, old_length = _fn("length", text), _fn("length", old)
    # The occurrences that do not overlap, counted without building anything.
    found = _case(
        (old_length == 0, _const(0)),
        otherwise=(length - _fn("length", _fn("replace", text, old, _const("")))) // old_length,
    )
    growth = _fn("length", new) - old_length
    if _is_omitted(call, 3):
        return _fn("dl_substitute", text, old, new, _NULL), _too_long(length + found * growth)
    instance = _int(args[3])
    size = _case((found < instance, length), otherwise=length + growth)
    return _fn("dl_substitute", text, old, new, instance), [
        (DOMAIN, instance < 1),
        (OVERFLOW, (instance >= 1) & (size > MAX_TEXT)),
    ]


def _replace(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    text, start, n = _text(args[0]), _int(args[1]), _int(args[2])
    after = _fn("least", _big(start) + n, _const(2_000_000_000)).cast("BIGINT")
    value = _fn(
        "concat", _fn("dl_left", text, start - 1), _text(args[3]), _fn("dl_tail", text, after)
    )
    length = _fn("length", text)
    head = _fn("least", _big(start) - 1, _big(length))
    tail = _fn("greatest", _big(length) - start + 1 - n, _const(0))
    kept = head + tail
    size = kept + _fn("length", _text(args[3]))
    return value, [
        (DOMAIN, _or(start < 1, n < 0)),
        (OVERFLOW, (start >= 1) & (n >= 0) & (size > MAX_TEXT)),
    ]


def _find(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    needle, text, start = _text(args[0]), _text(args[1]), _int(args[2])
    outside = _or(start < 1, start > _fn("length", text))
    place = _fn("strpos", _fn("dl_tail", text, start), needle)
    value = _case((place == 0, _NULL), otherwise=place + start - 1)
    return value, [(DOMAIN, outside), (NOT_AVAILABLE, ~outside & (place == 0))]


def _search(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    needle, text, start = _text(args[0]), _text(args[1]), _int(args[2])
    outside = _or(start < 1, start > _fn("length", text))
    # A needle with wildcards is turned into a pattern: a long one is refused, not compiled.
    too_long = _fn("length", needle) > MAX_WILDCARD
    place = _fn("dl_search", needle, _fn("dl_tail", text, start))
    missing = ~outside & ~too_long & place.isnull()
    value = _case((place.isnull(), _NULL), otherwise=place + start - 1)
    return value, [(DOMAIN, outside | too_long), (NOT_AVAILABLE, missing)]


def _exact(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    return _text(args[0]) == _text(args[1]), []


def _rept(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    text, n = _text(args[0]), _int(args[1])
    too_large = _big(_fn("length", text)) * n > MAX_TEXT
    value = _fn("repeat", text, _fn("least", n, _const(MAX_TEXT)))
    return value, [(DOMAIN, n < 0), (OVERFLOW, (n >= 0) & too_large)]


def _char(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    code = _int(args[0])
    outside = _or(code < 1, code > 255)
    return _fn("dl_try", _fn("chr", code.cast("INTEGER"))), [(DOMAIN, outside)]


def _code(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    text = _text(args[0])
    first = _fn("unicode", text)
    outside = _or(_fn("length", text) == 0, first > 255)
    return first, [(DOMAIN, outside)]


def _unichar(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    code = _int(args[0])
    outside = _or(code < 1, code > 0x10FFFF, (code >= 0xD800) & (code <= 0xDFFF))
    return _fn("dl_try", _fn("chr", code.cast("INTEGER"))), [(DOMAIN, outside)]


def _unicode(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    text = _text(args[0])
    return _fn("unicode", text), [(DOMAIN, _fn("length", text) == 0)]


def _t(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    if call.of == "text":
        return _text(args[0]), []
    return _const(""), []


def _around(before: bool) -> Plain:
    def build(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
        text, delimiter, instance = _text(args[0]), _text(args[1]), _int(args[2])
        found = _fn("len", _fn("string_split", text, delimiter)) - 1
        usable = (_fn("length", delimiter) > 0) & (instance != 0)
        missing = usable & ((instance > found) | (instance < -found))
        value = _fn("dl_around", text, delimiter, instance, _const(before))
        return value, [(DOMAIN, ~usable), (NOT_AVAILABLE, missing)]

    return build


def _splitpart(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    text, delimiter, index = _text(args[0]), _text(args[1]), _int(args[2])
    parts = _fn("string_split", text, delimiter)
    value = CoalesceOperator(_fn("list_extract", parts, index), _const(""))
    return value, [(DOMAIN, _or(_fn("length", delimiter) == 0, index < 1))]


def _pad(on_left: bool) -> Plain:
    def build(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
        text, length, filler = _text(args[0]), _int(args[1]), _text(args[2])
        missing = length - _fn("length", text)
        padding = _fn("dl_padding", filler, missing)
        padded = _fn("concat", padding, text) if on_left else _fn("concat", text, padding)
        value = _case((missing <= 0, text), otherwise=padded)
        own = [
            (DOMAIN, _or(length < 0, (missing > 0) & (_fn("length", filler) == 0))),
            (OVERFLOW, (length > MAX_TEXT) & (length >= 0)),
        ]
        return value, own

    return build


def _contains(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    return _fn("contains", _text(args[0]), _text(args[1])), []


# --- Regular expressions -----------------------------------------------------------------------


_ENGINE: Final = duckdb.connect(":memory:")
_ENGINE_LOCK: Final = threading.Lock()


@functools.lru_cache(maxsize=1024)
def _engine_accepts(pattern: str) -> bool:
    """Whether the engine compiles the pattern (RE2): asked once, before any row is read, so that
    a pattern the engine refuses never fails the query half way."""
    with _ENGINE_LOCK:
        try:
            _ENGINE.execute("SELECT regexp_matches('', ?)", [pattern])
        except duckdb.Error:
            return False
    return True


def _pattern(call: Call) -> str:
    value = _literal(call, 1, "the pattern")
    if not isinstance(value, str) or not _engine_accepts(value):
        raise ValidationFailedError(f"{call.op}: the pattern is not a regular expression of RE2")
    return value


def _count_groups(pattern: str) -> int:
    """The capturing groups of a pattern the engine accepted: a `(` that is not escaped, not in a
    class, not in `\\Q...\\E`, and not `(?` unless it is `(?P<`."""
    count, at = 0, 0
    while at < len(pattern):
        char = pattern[at]
        if char == "\\":
            if pattern.startswith("\\Q", at):
                end = pattern.find("\\E", at + 2)
                at = len(pattern) if end < 0 else end + 2
            else:
                at += 2
        elif char == "[":
            at += 1
            at += pattern.startswith("^", at)
            if pattern.startswith("]", at):
                at += 1
            while at < len(pattern) and pattern[at] != "]":
                if pattern.startswith("[:", at) and (end := pattern.find(":]", at + 2)) >= 0:
                    at = end + 2
                else:
                    at += 2 if pattern[at] == "\\" else 1
            at += 1
        else:
            if char == "(" and (not pattern.startswith("(?", at) or pattern.startswith("(?P<", at)):
                count += 1
            at += 1
    return count


def _checked_replacement(value: Any, groups: int) -> str:
    """`\\0` to `\\9` (of a group the pattern has) and `\\\\` are the only escapes."""
    if not isinstance(value, str):
        raise ValidationFailedError("the replacement must be a text written in the plan")
    at = 0
    while at < len(value):
        if value[at] == "\\":
            if at + 1 >= len(value) or not (value[at + 1] == "\\" or value[at + 1].isdecimal()):
                raise ValidationFailedError("a replacement has a backslash that stands for nothing")
            if value[at + 1].isdecimal() and (
                not value[at + 1].isascii() or int(value[at + 1]) > groups
            ):
                raise ValidationFailedError("a replacement has a backslash that stands for nothing")
            at += 2
        else:
            at += 1
    return value


def _regextest(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    return _fn("regexp_matches", _text(args[0]), _const(_pattern(call))), []


def _regexextract(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    group = _literal(call, 2, "the group")
    source = _pattern(call)
    if (
        not isinstance(group, int)
        or isinstance(group, bool)
        or not 0 <= group <= min(9, _count_groups(source))
    ):
        raise ValidationFailedError(
            "the group of REGEXEXTRACT is a whole number from 0 to 9 written in the plan, and the "
            "pattern has it"
        )
    text, pattern = _text(args[0]), _const(source)
    found = _fn("regexp_matches", text, pattern)
    value = _fn("regexp_extract", text, pattern, _const(group))
    return _case((~found, _NULL), otherwise=value), [(NOT_AVAILABLE, ~found)]


def _regexreplace(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    source = _pattern(call)
    replacement = _checked_replacement(_literal(call, 2, "the replacement"), _count_groups(source))
    text, pattern = _text(args[0]), _const(source)
    value = _fn("regexp_replace", text, pattern, _const(replacement), _const("g"))
    # What a match becomes: its literal characters, and the text of each group it reads (at most
    # the match). The most the result can be is then known before it is built.
    refs = literal = at = 0
    while at < len(replacement):
        if replacement[at] == "\\" and replacement[at + 1].isdecimal():
            refs += 1
        else:
            literal += 1
        at += 2 if replacement[at] == "\\" else 1
    if literal == 0 and refs == 0:
        return value, _too_long(_fn("length", text))
    found = _fn("regexp_extract_all", text, pattern)
    matched = _fn("length", _fn("array_to_string", found, _const("")))
    bound = _fn("length", text) - matched + _fn("len", found) * literal + matched * refs
    exceeds = _case((bound > MAX_TEXT, _TRUE), otherwise=_fn("length", value) > MAX_TEXT)
    return value, [(OVERFLOW, exceeds)]


# --- Numbers as text ---------------------------------------------------------------------------


def _digits_text(q: Expression, d: int, digits: int, grouping: bool) -> Expression:
    """The text of the integer `q` read as a number with `d` decimals (`d` may be negative: the
    integer is then a number of tens, hundreds...), at least `digits` integer digits, in groups of
    three when `grouping`."""
    text = q.cast("VARCHAR")
    if d >= 0:
        padded = _fn("dl_zeros", text, _const(d + 1))
        size = _fn("length", padded)
        whole = _fn("substr", padded, _const(1), size - d)
        fraction = _fn("substr", padded, size - d + 1)
    else:
        whole = _case(
            (q == 0, _const("0")),
            otherwise=_fn("concat", text, _fn("repeat", _const("0"), _const(-d))),
        )
        fraction = _const("")
    whole = _fn("dl_zeros", whole, _const(digits))
    if grouping:
        whole = _fn("dl_group3", whole)
    return _fn("concat", whole, _fn("concat", _const("."), fraction)) if d > 0 else whole


def _scaled(x: Expression, of: str, d: int, p: int) -> Expression:
    macro = {"number": "dl_scaled_double", "integer": "dl_scaled_integer"}.get(
        of, "dl_scaled_decimal"
    )
    return _fn(macro, x, _const(d), _const(p))


def _number_text(
    x: Expression,
    of: str,
    *,
    prefix: str = "",
    digits: int = 1,
    grouping: bool = False,
    decimals: int = 0,
    percent: bool = False,
    suffix: str = "",
) -> tuple[Expression, Own]:
    q = _scaled(x, of, decimals, 2 if percent else 0)
    text = _fn(
        "dl_format_number",
        q,
        x < 0,
        _const(decimals),
        _const(digits),
        _const(grouping),
        _const(prefix),
        _const("%" if percent else ""),
        _const(suffix),
    )
    return text, [(OVERFLOW, x.isnotnull() & q.isnull())]


def _text_number(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    spec = _number_spec(_literal(call, 1, "the format"))
    return _number_text(args[0].v, call.of or "number", **spec)


def _number_spec(text: Any) -> dict[str, Any]:
    try:
        items = json.loads(text) if isinstance(text, str) else None
    except ValueError:
        items = None
    ok = (
        isinstance(items, list)
        and len(items) == 6
        and isinstance(items[0], str)
        and isinstance(items[1], int)
        and not isinstance(items[1], bool)
        and 1 <= items[1] <= 15
        and isinstance(items[2], bool)
        and isinstance(items[3], int)
        and not isinstance(items[3], bool)
        and 0 <= items[3] <= 15
        and isinstance(items[4], bool)
        and isinstance(items[5], str)
    )
    if not ok:
        raise ValidationFailedError("a number format of a plan is a list the compiler writes")
    keys = ("prefix", "digits", "grouping", "decimals", "percent", "suffix")
    return dict(zip(keys, items or (), strict=True))


def _fixed(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    decimals = _literal(call, 1, "the number of decimals")
    commas = _literal(call, 2, "the choice of the separators")
    if not (
        isinstance(decimals, int)
        and not isinstance(decimals, bool)
        and -15 <= decimals <= 15
        and isinstance(commas, bool)
    ):
        raise ValidationFailedError("FIXED needs its decimals (-15 to 15) and its choice written")
    return _number_text(args[0].v, call.of or "number", decimals=decimals, grouping=not commas)


# --- Dates, times and instants as text -----------------------------------------------------------

TOKENS: Final = frozenset("yyyy yy mmmm mmm mm m dddd ddd dd d hh h nn n ss s ampm".split())


def _date_spec(text: Any) -> list[tuple[str, str]]:
    """The tokens and literals of a date format, as the compiler writes them."""
    try:
        items = json.loads(text) if isinstance(text, str) else None
    except ValueError:
        items = None
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_ITEMS:
        raise ValidationFailedError("a date format of a plan is a list the compiler writes")
    out: list[tuple[str, str]] = []
    for item in items:
        if (
            not isinstance(item, list)
            or len(item) != 2
            or not isinstance(item[1], str)
            or item[0] not in ("t", "l")
            or (item[0] == "t" and item[1] not in TOKENS)
        ):
            raise ValidationFailedError("a date format of a plan is a list the compiler writes")
        out.append((item[0], item[1]))
    return out


def _naive(x: Expression, of: str) -> Expression:
    """The fields of a value, as a timestamp without a zone: a date at midnight, an instant in
    UTC, a time on the first day of the epoch."""
    if of == "datetime":
        return _fn("timezone", _const("UTC"), x)
    if of == "time":
        return ConstantExpression(_EPOCH_DAY) + x
    return x.cast("TIMESTAMP")


def _two(value: Expression) -> Expression:
    return _fn("lpad", value.cast("VARCHAR"), _const(2), _const("0"))


def _token_text(token: str, stamp: Expression, twelve: bool) -> Expression:
    year, month, day = _fn("year", stamp), _fn("month", stamp), _fn("day", stamp)
    hour, minute, second = _fn("hour", stamp), _fn("minute", stamp), _fn("second", stamp)
    clock = ((hour + 11) % 12) + 1 if twelve else hour
    text: Callable[[], Expression] = {
        "yyyy": lambda: _fn("lpad", year.cast("VARCHAR"), _const(4), _const("0")),
        "yy": lambda: _two(year % 100),
        "mmmm": lambda: _fn("monthname", stamp),
        "mmm": lambda: _fn("substr", _fn("monthname", stamp), _const(1), _const(3)),
        "mm": lambda: _two(month),
        "m": lambda: month.cast("VARCHAR"),
        "dddd": lambda: _fn("dayname", stamp),
        "ddd": lambda: _fn("substr", _fn("dayname", stamp), _const(1), _const(3)),
        "dd": lambda: _two(day),
        "d": lambda: day.cast("VARCHAR"),
        "hh": lambda: _two(clock),
        "h": lambda: clock.cast("VARCHAR"),
        "nn": lambda: _two(minute),
        "n": lambda: minute.cast("VARCHAR"),
        "ss": lambda: _two(second),
        "s": lambda: second.cast("VARCHAR"),
        "ampm": lambda: _case((hour < 12, _const("AM")), otherwise=_const("PM")),
    }[token]
    return text()


def _text_date(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    spec = _date_spec(_literal(call, 1, "the format"))
    of = call.of or "date"
    if of not in ("date", "datetime", "time"):
        raise ValidationFailedError("TEXT of a date takes a date, an instant or a time")
    stamp = _naive(args[0].v, of)
    twelve = any(kind == "t" and text == "ampm" for kind, text in spec)
    parts = [
        _token_text(text, stamp, twelve) if kind == "t" else _const(text) for kind, text in spec
    ]
    return _case((args[0].v.isnull(), _NULL), otherwise=_fn("concat", *parts)), []


# --- Dates from text ---------------------------------------------------------------------------

_DIRECTIVES: Final = {
    "yyyy": "%Y", "mmmm": "%B", "mmm": "%b", "mm": "%m", "m": "%m", "dd": "%d", "d": "%d",
    "nn": "%M", "n": "%M", "ss": "%S", "s": "%S", "ampm": "%p",
}  # fmt: skip


def _read_format(text: Any, with_time: bool) -> str:
    """The reading format of the engine for a checked specification."""
    spec = _date_spec(text)
    tokens = [t for kind, t in spec if kind == "t"]
    twelve = "ampm" in tokens
    needed = [
        any(t == "yyyy" for t in tokens),
        any(t in ("m", "mm", "mmm", "mmmm") for t in tokens),
        any(t in ("d", "dd") for t in tokens),
    ]
    refused = {"yy", "ddd", "dddd"} | (
        set() if with_time else {"hh", "h", "nn", "n", "ss", "s", "ampm"}
    )
    if not all(needed) or refused & set(tokens):
        raise ValidationFailedError("a format that reads a date needs a year, a month and a day")
    if (
        "ampm" in tokens or "nn" in tokens or "n" in tokens or "ss" in tokens or "s" in tokens
    ) and not ("h" in tokens or "hh" in tokens):
        raise ValidationFailedError("a format that reads minutes needs hours")
    out: list[str] = []
    for kind, text in spec:
        if kind == "l":
            out.append(text.replace("%", "%%"))
        elif text in ("h", "hh"):
            out.append("%I" if twelve else "%H")
        else:
            out.append(_DIRECTIVES[text])
    return "".join(out)


def _parse_date(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    text = args[0].v
    spec = _literal(call, 1, "the format")
    if spec is None:
        raise ValidationFailedError("parse_date needs a format")
    read = _fn("try_strptime", text, _const(_read_format(spec, with_time=False)))
    value = _case((_yes(_in_years(read)), read.cast("DATE")), otherwise=_NULL)
    return value, [(INVALID_CONVERSION, text.isnotnull() & value.isnull())]


def _in_years(stamp: Expression) -> Expression:
    """Whether a timestamp is in the years 1 to 9999 (a date of year 0 is not one)."""
    return (_fn("year", stamp) >= 1) & (_fn("year", stamp) <= 9999)


def _zone_ok(zone: Expression) -> Expression:
    return _yes(_fn("list_contains", _const(list(zones.ZONES)), zone))


def _parse_datetime(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    text = args[0].v
    if _is_omitted(call, 1):
        naive = _fn("dl_text_naive", text)
    else:
        read = _fn(
            "try_strptime", text, _const(_read_format(_literal(call, 1, "the format"), True))
        )
        naive = _case((_yes(_in_years(read)), read), otherwise=_NULL)
    own: Own = [(INVALID_CONVERSION, text.isnotnull() & naive.isnull())]
    if _is_omitted(call, 2):
        return _fn("timezone", _const("UTC"), naive), own
    zone = args[2].v
    ok = _zone_ok(zone)
    instant = _fn("dl_try", _fn("dl_local_instant", naive, zone))
    value = _case(
        (naive.isnull() | ~ok, _NULL),
        (_yes(_in_years(_fn("timezone", _const("UTC"), instant))), instant),
        otherwise=_NULL,
    )
    return value, [
        *own,
        (DOMAIN, naive.isnotnull() & ~ok),
        (OVERFLOW, naive.isnotnull() & ok & value.isnull()),
    ]


# --- Dates and times ---------------------------------------------------------------------------

_EPOCH_DAY: Final = datetime.date(1970, 1, 1)
_EPOCH_INSTANT: Final = datetime.datetime(1970, 1, 1, tzinfo=datetime.UTC)
_MICROSECOND: Final = datetime.timedelta(microseconds=1)


def _today(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    return _const(_need_now(context).date()), []


def _now(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    instant = _need_now(context)
    micros = (instant - _EPOCH_INSTANT) // _MICROSECOND
    return _fn("make_timestamptz", _const(micros)), []


def _date(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    year, month, day = (_int(a) for a in args)
    value = _fn("dl_date", year, month, day)
    return value, [(OVERFLOW, value.isnull())]


def _time(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    value = _fn("dl_time", *(_int(a) for a in args))
    return value, [(DOMAIN, value.isnull())]


def _part(name: str) -> Plain:
    def build(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
        return _fn(name, args[0].v), []

    return build


def _weekday(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    day, kind = args[0].v, _int(args[1])
    iso = _fn("isodow", day)
    shifted = ((iso - 1 - (kind - 11)) % 7 + 7) % 7 + 1
    value = _case(
        (kind == 1, iso % 7 + 1),
        (kind == 2, iso),
        (kind == 3, iso - 1),
        ((kind >= 11) & (kind <= 17), shifted),
        otherwise=_NULL,
    )
    known = _or(kind == 1, kind == 2, kind == 3, (kind >= 11) & (kind <= 17))
    return value, [(DOMAIN, day.isnotnull() & ~known)]


def _weeknum(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    day, kind = args[0].v, _int(args[1])
    first = _case((kind == 1, _const(6)), (kind == 2, _const(0)), otherwise=kind - 11)
    value = _case(
        (kind == 21, _fn("weekofyear", day)),
        ((kind == 1) | (kind == 2) | ((kind >= 11) & (kind <= 17)), _fn("dl_weeknum", day, first)),
        otherwise=_NULL,
    )
    known = _or(kind == 1, kind == 2, kind == 21, (kind >= 11) & (kind <= 17))
    return value, [(DOMAIN, day.isnotnull() & ~known)]


def _isoweeknum(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    return _fn("weekofyear", args[0].v), []


def _eomonth(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    value = _fn("dl_eomonth", args[0].v, _big(_int(args[1])))
    return value, [(OVERFLOW, args[0].v.isnotnull() & value.isnull())]


def _edate(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    value = _fn("dl_add_months", args[0].v, _big(_int(args[1])))
    return value, [(OVERFLOW, args[0].v.isnotnull() & value.isnull())]


def _datedif(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    start, end = args[0].v, args[1].v
    unit = _fn("upper", CoalesceOperator(args[2].v, _const("")))
    months = _fn("dl_months_between", start, end)
    value = _case(
        (unit == _const("Y"), months // 12),
        (unit == _const("M"), months),
        (unit == _const("D"), _fn("date_diff", _const("day"), start, end)),
        (unit == _const("YM"), months % 12),
        otherwise=_NULL,
    )
    both = start.isnotnull() & end.isnotnull()
    known = _or(unit == _const("Y"), unit == _const("M"), unit == _const("D"), unit == _const("YM"))
    return value, [(DOMAIN, both & _or(start > end, ~known))]


def _days(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    end, start = args[0].v, args[1].v
    return _fn("date_diff", _const("day"), start, end), []


def _networkdays(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    start, end = args[0].v, args[1].v
    value = _case(
        (start <= end, _fn("dl_networkdays", start, end)),
        otherwise=-_fn("dl_networkdays", end, start),
    )
    return value, []


def _workday(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    start, days = args[0].v, _big(_int(args[1]))
    value = _fn("dl_workday", start, days)
    return value, [(OVERFLOW, start.isnotnull() & value.isnull())]


def _yearfrac(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    start, end, basis = args[0].v, args[1].v, _int(args[2])
    low, high = _fn("least", start, end), _fn("greatest", start, end)
    days = _fn("date_diff", _const("day"), low, high)
    value = _case(
        (start.isnull() | end.isnull(), _NULL),
        (basis == 0, _fn("dl_30_360_us", low, high)),
        (basis == 1, _fn("dl_act_act", low, high)),
        (basis == 2, days / 360.0),
        (basis == 3, days / 365.0),
        (basis == 4, _fn("dl_30_360_eu", low, high)),
        otherwise=_NULL,
    )
    known = (basis >= 0) & (basis <= 4)
    return value, [(DOMAIN, start.isnotnull() & end.isnotnull() & ~known)]


_DAY_UNITS: Final = {"day": 1, "days": 1, "week": 7, "weeks": 7}
_MONTH_UNITS: Final = {
    "month": 1,
    "months": 1,
    "quarter": 3,
    "quarters": 3,
    "year": 12,
    "years": 12,
}
_CLOCK_UNITS: Final = {
    "hour": 3600,
    "hours": 3600,
    "minute": 60,
    "minutes": 60,
    "second": 1,
    "seconds": 1,
}


def _unit_of(call: Call, args: list[_Val], index: int) -> Expression:
    return _fn("lower", CoalesceOperator(args[index].v, _const("")))


def _lookup(unit: Expression, table: dict[str, int]) -> Expression:
    """The number a unit stands for in `table`, empty for any other."""
    return _case(
        *((unit == _const(name), _const(number)) for name, number in table.items()), otherwise=_NULL
    )


def _dateadd(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    value, n = args[0].v, _big(_int(args[1]))
    unit = _unit_of(call, args, 2)
    days, months = _lookup(unit, _DAY_UNITS), _lookup(unit, _MONTH_UNITS)
    clock = _lookup(unit, _CLOCK_UNITS)
    if call.of == "datetime":
        stamp = _naive(value, "datetime")
        date_part = stamp.cast("DATE")
        by_days = _fn("dl_try", stamp + _fn("to_days", (n * days).cast("INTEGER")))
        by_months = _fn(
            "dl_try",
            _fn("dl_add_months", date_part, n * months).cast("TIMESTAMP")
            + (stamp - date_part.cast("TIMESTAMP")),
        )
        by_clock = _fn("dl_try", stamp + _fn("to_seconds", (n * clock).cast("DOUBLE")))
        moved = _case(
            (days.isnotnull(), by_days),
            (months.isnotnull(), by_months),
            (clock.isnotnull(), by_clock),
            otherwise=_NULL,
        )
        inside = _yes((_fn("year", moved) >= 1) & (_fn("year", moved) <= 9999))
        result = _case((inside, _fn("timezone", _const("UTC"), moved)), otherwise=_NULL)
        known = _or(days.isnotnull(), months.isnotnull(), clock.isnotnull())
    else:
        by_days = _fn("dl_add_days", value, n * days)
        by_months = _fn("dl_add_months", value, n * months)
        result = _case(
            (days.isnotnull(), by_days), (months.isnotnull(), by_months), otherwise=_NULL
        )
        known = _or(days.isnotnull(), months.isnotnull())
    present = value.isnotnull()
    return result, [(DOMAIN, present & ~known), (OVERFLOW, present & known & result.isnull())]


def _datetrunc(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    value = args[0].v
    unit = _unit_of(call, args, 1)
    day = value if call.of != "datetime" else _naive(value, "datetime").cast("DATE")
    year, month = _fn("year", day), _fn("month", day)
    cut = _case(
        (unit == _const("year"), _fn("make_date", year, _const(1), _const(1))),
        (unit == _const("quarter"), _fn("make_date", year, (month - 1) // 3 * 3 + 1, _const(1))),
        (unit == _const("month"), _fn("make_date", year, month, _const(1))),
        (unit == _const("week"), day - (_fn("isodow", day) - 1).cast("INTEGER")),
        (unit == _const("day"), day),
        otherwise=_NULL,
    )
    calendar = _or(
        unit == _const("year"),
        unit == _const("quarter"),
        unit == _const("month"),
        unit == _const("week"),
        unit == _const("day"),
    )
    if call.of == "datetime":
        stamp = _naive(value, "datetime")
        clock = _or(unit == _const("hour"), unit == _const("minute"), unit == _const("second"))
        truncated = _case(
            (calendar, cut.cast("TIMESTAMP")),
            (clock, _fn("date_trunc", unit, stamp)),
            otherwise=_NULL,
        )
        result = _fn("timezone", _const("UTC"), truncated)
        known = calendar | clock
    else:
        result, known = cut, calendar
    return result, [(DOMAIN, value.isnotnull() & ~_yes(known))]


def _converttz(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
    value, source, target = args[0].v, args[1].v, args[2].v
    ok = _zone_ok(source) & _zone_ok(target)
    wall = _naive(value, "datetime")
    instant = _fn("dl_try", _fn("dl_local_instant", wall, source))
    local = _fn("dl_try", _fn("timezone", target, instant))
    result = _case(
        (~ok, _NULL),
        (_yes(_in_years(local)), _fn("timezone", _const("UTC"), local)),
        otherwise=_NULL,
    )
    present = value.isnotnull()
    return result, [(DOMAIN, present & ~ok), (OVERFLOW, present & ok & result.isnull())]


def _names(name: str) -> Plain:
    def build(context: _Context, call: Call, args: list[_Val]) -> tuple[Expression, Own]:
        full = _fn(name, args[0].v)
        short = _fn("substr", full, _const(1), _const(3))
        return _case((_yes(args[1].v), short), otherwise=full), []

    return build


PLAIN: Final[dict[str, Plain]] = {
    "len": _len,
    "left": _left,
    "right": _right,
    "mid": _mid,
    "upper": _by_name("upper"),
    "lower": _by_name("lower"),
    "proper": _by_name("dl_proper"),
    "trim": _by_name("dl_trim"),
    "clean": _by_name("dl_clean"),
    "concat_all": _concat_all,
    "substitute": _substitute,
    "replace": _replace,
    "find": _find,
    "search": _search,
    "exact": _exact,
    "rept": _rept,
    "text_number": _text_number,
    "text_date": _text_date,
    "fixed": _fixed,
    "char": _char,
    "code": _code,
    "unichar": _unichar,
    "unicode": _unicode,
    "t": _t,
    "textbefore": _around(before=True),
    "textafter": _around(before=False),
    "splitpart": _splitpart,
    "regextest": _regextest,
    "regexextract": _regexextract,
    "regexreplace": _regexreplace,
    "padleft": _pad(on_left=True),
    "padright": _pad(on_left=False),
    "contains": _contains,
    "today": _today,
    "now": _now,
    "date": _date,
    "time": _time,
    "parse_date": _parse_date,
    "parse_datetime": _parse_datetime,
    "year": _part("year"),
    "month": _part("month"),
    "day": _part("day"),
    "quarter": _part("quarter"),
    "hour": _part("hour"),
    "minute": _part("minute"),
    "second": _part("second"),
    "weekday": _weekday,
    "weeknum": _weeknum,
    "isoweeknum": _isoweeknum,
    "eomonth": _eomonth,
    "edate": _edate,
    "datedif": _datedif,
    "days": _days,
    "networkdays": _networkdays,
    "workday": _workday,
    "yearfrac": _yearfrac,
    "dateadd": _dateadd,
    "datetrunc": _datetrunc,
    "converttz": _converttz,
    "monthname": _names("monthname"),
    "dayname": _names("dayname"),
}
