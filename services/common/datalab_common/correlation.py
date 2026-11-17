# SPDX-License-Identifier: AGPL-3.0-or-later
"""Correlation identifier of the current request or job (NFR-OPS-005).

It is created at the gateway and passed to the service in `X-DL-Request-Id`; a client's W3C
`traceparent` is honoured by using its trace id. When neither is present or well formed, the
service creates one. The identifier is 32 lower-case hexadecimal digits, the shape of a W3C trace
id, so that trace export (WP-M8-09) can use it unchanged. It is attached to every log line, to the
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
TRACEPARENT: Final = "traceparent"
IDENTIFIER = re.compile(r"^[0-9a-f]{32}$")
# version 00, trace id, parent id, flags (W3C Trace Context, level 1).
TRACE_CONTEXT = re.compile(r"^00-([0-9a-f]{32})-([0-9a-f]{16})-[0-9a-f]{2}$")
INVALID: Final = "0" * 32

_current: ContextVar[str | None] = ContextVar("correlation_id", default=None)


def new() -> str:
    return secrets.token_hex(16)


def valid(identifier: str) -> bool:
    return bool(IDENTIFIER.match(identifier)) and identifier != INVALID


def from_headers(headers: Mapping[str, str]) -> str:
    """The identifier received from the gateway or the client's trace context, or a new one."""
    received = headers.get(HEADER.lower(), "").strip().lower()
    if valid(received):
        return received
    if match := TRACE_CONTEXT.match(headers.get(TRACEPARENT, "").strip().lower()):
        trace_id, parent_id = match.groups()
        if valid(trace_id) and parent_id != "0" * 16:
            return trace_id
    return new()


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
