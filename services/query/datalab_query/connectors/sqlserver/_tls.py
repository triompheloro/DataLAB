# SPDX-License-Identifier: AGPL-3.0-or-later
"""TLS of python-tds, arranged for one connection (FR-PREP-008).

python-tds takes a file of certificate authorities and checks the server's name against the host
it is given, which is the checked address, never a name. Two of its functions are replaced, once,
and act only on the thread that opens a connection through `arranged`: the name checked is the
server's own name (`names_match`, because python-tds' own check uses a pyOpenSSL method that no
longer exists), and a connection that turns verification off accepts any certificate. On any other
thread a call is handled as python-tds does.
"""

import contextlib
import ipaddress
import os
import ssl
import tempfile
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, Final

import OpenSSL.SSL
from cryptography import x509
from cryptography.x509.oid import NameOID
from pytds import tds_socket as pytds_socket  # type: ignore[import-untyped]  # no types
from pytds import tls as pytds_tls

from datalab_query.connectors.protocol import ConnectorError, Tls

_state = threading.local()
_lock = threading.Lock()
_installed: list[bool] = []
_original_context: Final = pytds_tls.create_context


def _label_matches(pattern: str, name: str) -> bool:
    """One name of the certificate against the server's name: exact, or `*.` standing for exactly
    one label (RFC 6125), case-insensitive."""
    pattern, name = pattern.lower().rstrip("."), name.lower().rstrip(".")
    if not pattern.startswith("*."):
        return pattern == name
    if "." not in pattern[2:]:
        return False  # `*.com`: a wildcard over a whole top-level domain is no name
    first, _, rest = name.partition(".")
    return bool(first) and rest == pattern[2:]


def names_match(certificate: x509.Certificate, name: str) -> bool:
    """Whether `certificate` is valid for the server called `name` (a host name or an address):
    by its subject alternative names, or by its common name only when it has none. python-tds'
    own check reads the certificate through a method that pyOpenSSL no longer has."""
    try:
        address = ipaddress.ip_address(name.strip("[]"))
    except ValueError:
        address = None
    try:
        san = certificate.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except x509.ExtensionNotFound:
        if address is not None:
            return False
        common = certificate.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
        return any(_label_matches(str(item.value), name) for item in common)
    if address is not None:
        return address in san.get_values_for_type(x509.IPAddress)
    return any(_label_matches(dns, name) for dns in san.get_values_for_type(x509.DNSName))


def _validate(cert: Any, name: bytes) -> bool:
    expected = getattr(_state, "name", None) or name.decode("ascii")
    return names_match(cert.to_cryptography(), expected)


def _context(cafile: str) -> Any:
    if getattr(_state, "verify", True):
        return _original_context(cafile)
    context = OpenSSL.SSL.Context(OpenSSL.SSL.TLS_CLIENT_METHOD)
    context.set_min_proto_version(OpenSSL.SSL.TLS1_2_VERSION)
    context.set_verify(OpenSSL.SSL.VERIFY_NONE)
    return context


def refusing_routes(login: Callable[[Any], Any]) -> Callable[[Any], Any]:
    """`login` of python-tds, refusing the routing a server may answer with: python-tds would
    reconnect to the host the server names, resolved by the system, outside the guard (T-SRC-02)."""

    def refuse(session: Any) -> Any:
        route = login(session)
        if route is not None:
            raise ConnectorError("failed", "the server asked for a connection to another host")
        return None

    return refuse


def _install() -> None:
    with _lock:
        if not _installed:
            pytds_socket._TdsSocket.login = refusing_routes(pytds_socket._TdsSocket.login)
            pytds_tls.validate_host = _validate
            pytds_tls.create_context = _context
            _installed.append(True)


BUNDLES: Final = ("/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt")


def _system_authorities() -> str:
    """The system's bundle of authorities as one file, which python-tds needs."""
    paths = ssl.get_default_verify_paths()
    for candidate in (paths.cafile, paths.openssl_cafile, *BUNDLES):
        if candidate and Path(candidate).is_file():
            return candidate
    raise ConnectorError("tls_failed", "no system certificate authorities were found")


@contextlib.contextmanager
def arranged(tls: Tls, server_name: str) -> Iterator[str]:
    """The file of authorities to give python-tds (it turns TLS on), with the server's name and
    the verification choice in force on this thread until the block ends."""
    _install()
    _state.name = server_name
    _state.verify = tls.verify
    with tempfile.TemporaryDirectory() as folder:
        try:
            if tls.ca_certificate:
                path = str(Path(folder) / "authority.pem")
                descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(descriptor, "w", encoding="ascii") as written:
                    written.write(tls.ca_certificate)
                yield path
            else:
                yield _system_authorities()
        finally:
            _state.name = None
            _state.verify = True
