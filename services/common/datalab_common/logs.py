# SPDX-License-Identifier: AGPL-3.0-or-later
"""Structured logs: one JSON object per line on standard output (NFR-OPS-004).

Fixed fields, in this order: `time`, `level`, `service`, `event`, `correlation_id`, `user_id`,
`message`, then the event's own fields (conventions.md, "Logging, metrics and traces"). A field
whose name is on the forbidden list (secrets, tokens, cell values, query results, file contents,
SQL text) is replaced by a marker whatever its value, at any depth.

    log = get_logger(__name__)
    log.info("storage.written", "File stored", size_bytes=1024)
"""

import json
import logging
import re
import sys
import traceback
from collections.abc import Mapping
from types import TracebackType
from typing import Final, TextIO

from datalab_common import correlation
from datalab_common.clock import Clock, SystemClock

REDACTED: Final = "[redacted]"
EVENT_NAME = re.compile(r"[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+")
FIXED: Final = ("time", "level", "service", "event", "correlation_id", "user_id", "message")
# Secret words make a field name forbidden wherever they appear in it (`oidc_client_secret`).
# Data words make it forbidden when they end it (`cell_value`, `sql`), so that a count or a hash
# of them (`row_count`, `sql_hash`) can be logged. Words are split on '_', '-' and case.
SECRET_WORDS: Final = frozenset(
    {
        "password",
        "passwd",
        "passphrase",
        "secret",
        "token",
        "credential",
        "credentials",
        "authorization",
        "cookie",
        "cookies",
        "apikey",
    }
)
DATA_WORDS: Final = frozenset(
    {
        "sql",
        "cell",
        "cells",
        "row",
        "rows",
        "value",
        "values",
        "result",
        "results",
        "content",
        "contents",
        "body",
        "payload",
        "data",
        "query",
        "statement",
        "params",
        "parameters",
    }
)
FORBIDDEN_NAMES: Final = frozenset(
    {"api_key", "private_key", "access_key", "set_cookie", "sql_text", "query_text"}
)
LEVELS: Final = {
    "debug": logging.DEBUG,
    "info": logging.INFO,
    "warning": logging.WARNING,
    "error": logging.ERROR,
}
_EVENT = "dl_event"
_FIELDS = "dl_fields"
_WORD = re.compile(r"[A-Z]?[a-z0-9]+|[A-Z]+(?![a-z])")


def forbidden(name: str) -> bool:
    words = [word.lower() for word in _WORD.findall(name)]
    if not words:
        return False
    joined = "_".join(words)
    return (
        any(joined.endswith(compound) for compound in FORBIDDEN_NAMES)
        or any(word in SECRET_WORDS for word in words)
        or words[-1] in DATA_WORDS
    )


def redact(value: object) -> object:
    """Replace the values of forbidden field names, in mappings and lists at any depth."""
    if isinstance(value, Mapping):
        return {
            str(key): REDACTED if forbidden(str(key)) else redact(item)
            for key, item in value.items()
        }
    if isinstance(value, list | tuple | set | frozenset):
        return [redact(item) for item in value]
    return value


def exception_fields(error: BaseException, tb: TracebackType | None) -> dict[str, object]:
    """The exception's type and where it was raised. Its message is left out: it can hold data
    values (a key that was not found, a row that failed), which logs never contain."""
    frames = [
        f"{frame.filename}:{frame.lineno} in {frame.name}" for frame in traceback.extract_tb(tb)
    ]
    return {
        "exception_type": f"{type(error).__module__}.{type(error).__qualname__}",
        "frames": frames,
    }


class JsonFormatter(logging.Formatter):
    def __init__(self, service: str, clock: Clock) -> None:
        super().__init__()
        self.service = service
        self.clock = clock

    def format(self, record: logging.LogRecord) -> str:
        fields = getattr(record, _FIELDS, {})
        line: dict[str, object] = {
            "time": self.clock.now().isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "level": record.levelname.lower(),
            "service": self.service,
            "event": getattr(record, _EVENT, "log.record"),
            "correlation_id": correlation.current(),
            "user_id": None,
            # A record from a library carries a formatted message; it is kept as the message,
            # since libraries are not given data values by DataLab code.
            "message": record.getMessage(),
        }
        if record.exc_info and record.exc_info[1] is not None:
            line.update(exception_fields(record.exc_info[1], record.exc_info[2]))
        for name, value in fields.items():
            if name not in FIXED:
                line[name] = REDACTED if forbidden(name) else redact(value)
        return json.dumps(line, ensure_ascii=False, default=str, separators=(",", ":"))


class EventLogger:
    """A logger whose lines have a stable event name and machine-readable fields."""

    def __init__(self, logger: logging.Logger) -> None:
        self._logger = logger

    def _log(
        self,
        level: int,
        event: str,
        message: str,
        fields: dict[str, object],
        error: BaseException | None = None,
    ) -> None:
        if not EVENT_NAME.fullmatch(event):
            raise ValueError("an event name is lower case and dotted, like 'query.executed'")
        if self._logger.isEnabledFor(level):
            exc_info = (type(error), error, error.__traceback__) if error else None
            self._logger.log(
                level,
                message,
                exc_info=exc_info,
                extra={_EVENT: event, _FIELDS: fields},
                stacklevel=3,
            )

    def debug(self, event: str, message: str, **fields: object) -> None:
        self._log(logging.DEBUG, event, message, fields)

    def info(self, event: str, message: str, **fields: object) -> None:
        self._log(logging.INFO, event, message, fields)

    def warning(self, event: str, message: str, **fields: object) -> None:
        self._log(logging.WARNING, event, message, fields)

    def error(
        self, event: str, message: str, *, error: BaseException | None = None, **fields: object
    ) -> None:
        self._log(logging.ERROR, event, message, fields, error)


def get_logger(name: str) -> EventLogger:
    return EventLogger(logging.getLogger(name))


def configure(
    service: str, level: str, *, clock: Clock | None = None, stream: TextIO | None = None
) -> None:
    """Send every log record of the process, libraries included, as JSON to `stream`."""
    handler = logging.StreamHandler(stream or sys.stdout)
    handler.setFormatter(JsonFormatter(service, clock or SystemClock()))
    root = logging.getLogger()
    for existing in list(root.handlers):
        root.removeHandler(existing)
    root.addHandler(handler)
    root.setLevel(LEVELS[level])
    # Libraries log through the root handler only, so every line has the same format.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access", "fastapi", "httpx"):
        library = logging.getLogger(name)
        library.handlers.clear()
        library.propagate = True
        library.setLevel(logging.NOTSET)
    # Request lines are written by DataLab's middleware with the route, not the raw path. The
    # HTTP client libraries write full addresses, query strings included, at level info.
    logging.getLogger("uvicorn.access").disabled = True
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(max(logging.WARNING, LEVELS[level]))
