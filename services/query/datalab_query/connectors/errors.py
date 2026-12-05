# SPDX-License-Identifier: AGPL-3.0-or-later
"""Telling the causes of a failed connection apart, for the hint the dialog shows (SCR-PREP-01:
host unreachable, authentication, TLS). The message is always the driver's own."""

import ssl
from typing import Final

TLS_WORDS: Final = ("ssl", "tls", "certificate")


def network_code(error: BaseException) -> str | None:
    """`tls_failed`, `timeout` or `unreachable` for a failure of the network or of TLS itself;
    None when the server answered and the failure is its own."""
    if isinstance(error, ssl.SSLError):
        return "tls_failed"
    if isinstance(error, TimeoutError):
        return "timeout"
    if isinstance(error, OSError):
        return "unreachable"
    return None


def mentions_tls(message: str) -> bool:
    text = message.lower()
    return any(word in text for word in TLS_WORDS)
