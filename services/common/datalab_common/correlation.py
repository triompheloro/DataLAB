# SPDX-License-Identifier: AGPL-3.0-or-later
"""Correlation identifier of the current request or job (NFR-OPS-005).

One identifier per request: the gateway creates it and passes it in `X-DL-Request-Id`, replacing
any value a client sent; a service calling another passes its own. When the header is absent or
malformed, the service creates one. It is never taken from a client's `traceparent`: a trace id
is shared by many requests, and the identifier must name one (it is the `reference` of an error,
which matches one log entry). A client's trace context is carried into traces by WP-M8-09.
The identifier is 32 lower-case hexadecimal digits. It is attached to every log line, to the
`X-DL-Request-Id` response header, to the `reference` of error responses and to calls between
services.
"""

import re
import secrets
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Final

HEADER: Final = "X-DL-Request-Id"
IDENTIFIER = re.compile(r"[0-9a-f]{32}")
UUID_FORM = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
INVALID: Final = "0" * 32

_current: ContextVar[str | None] = ContextVar("correlation_id", default=None)


def new() -> str:
    return secrets.token_hex(16)


def valid(identifier: str) -> bool:
    return bool(IDENTIFIER.fullmatch(identifier)) and identifier != INVALID


def from_headers(headers: Mapping[str, str]) -> str:
    """The identifier received from the gateway or a calling service, or a new one."""
    received = headers.get(HEADER.lower(), "").strip().lower()
    # The gateway writes the id in the canonical UUID form; the dashes are not part of it.
    if UUID_FORM.fullmatch(received):
        received = received.replace("-", "")
    return received if valid(received) else new()


def current() -> str | None:
    return _current.get()


@contextmanager
def bound(identifier: str) -> Iterator[str]:
    """Make `identifier` the current correlation identifier inside the block."""
    if not valid(identifier):
        raise ValueError("a correlation identifier is 32 lower-case hexadecimal digits")
    token = _current.set(identifier)
    try:
        yield identifier
    finally:
        _current.reset(token)


def outgoing_headers() -> dict[str, str]:
    """Headers that carry the current identifier on a call to another DataLab service."""
    identifier = current()
    return {HEADER: identifier} if identifier else {}
