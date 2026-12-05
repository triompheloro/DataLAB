# SPDX-License-Identifier: AGPL-3.0-or-later
"""TLS to a source database (FR-PREP-008; secrets-and-crypto.md, "Transport").

The connection is made to the address the guard checked, so the server's name cannot be the host
the driver is given: the context names the server itself, whatever the driver asks.
"""

import ssl
from typing import Any

from datalab_query.connectors.protocol import MAX_CERTIFICATE_BYTES, Tls


class InvalidCertificateError(ValueError):
    """The certificate authority is not a PEM bundle of certificates."""


class NamedContext(ssl.SSLContext):
    """A client context that always names `server_name` to the server and checks it against the
    certificate, whatever host the driver passes (it passes the checked address)."""

    server_name: str = ""

    def wrap_socket(self, sock: Any, *arguments: Any, **options: Any) -> Any:
        options["server_hostname"] = self.server_name
        return super().wrap_socket(sock, *arguments, **options)


def check_certificate(pem: str) -> None:
    """Refuse text that is not a PEM bundle of at least one certificate, or is too large."""
    if len(pem.encode("utf-8")) > MAX_CERTIFICATE_BYTES or "BEGIN CERTIFICATE" not in pem:
        raise InvalidCertificateError("not a certificate")
    try:
        ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT).load_verify_locations(cadata=pem)
    except ssl.SSLError, ValueError:
        raise InvalidCertificateError("not a certificate") from None


def context(tls: Tls, server_name: str) -> NamedContext:
    """The client context of a connection: TLS 1.2 or later, the server verified against the
    given authority (or the system's), unless the connection explicitly turns it off."""
    made = NamedContext(ssl.PROTOCOL_TLS_CLIENT)
    made.server_name = server_name
    made.minimum_version = ssl.TLSVersion.TLSv1_2
    if not tls.verify:
        made.check_hostname = False
        made.verify_mode = ssl.CERT_NONE
        return made
    made.check_hostname = True
    made.verify_mode = ssl.CERT_REQUIRED
    if tls.ca_certificate:
        made.load_verify_locations(cadata=tls.ca_certificate)
    else:
        made.load_default_certs()
    return made
