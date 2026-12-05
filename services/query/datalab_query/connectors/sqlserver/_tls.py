# SPDX-License-Identifier: AGPL-3.0-or-later
"""TLS of python-tds, arranged for one connection (FR-PREP-008).

python-tds takes a file of certificate authorities and checks the server's name against the host
it is given, which is the checked address, never a name. Two of its functions are wrapped, once,
and act only on the thread that opens a connection through `arranged`: the name checked is the
server's own name, and a connection that turns verification off accepts any certificate. On any
other thread the original functions run unchanged.
"""

import contextlib
import os
import ssl
import tempfile
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Final

import OpenSSL.SSL
from pytds import tls as pytds_tls  # type: ignore[import-untyped]  # no types

from datalab_query.connectors.protocol import ConnectorError, Tls

_state = threading.local()
_lock = threading.Lock()
_installed: list[bool] = []
_original_validate: Final = pytds_tls.validate_host
_original_context: Final = pytds_tls.create_context


def _validate(cert: Any, name: bytes) -> bool:
    expected = getattr(_state, "name", None)
    return bool(_original_validate(cert, expected.encode("ascii") if expected else name))


def _context(cafile: str) -> Any:
    if getattr(_state, "verify", True):
        return _original_context(cafile)
    context = OpenSSL.SSL.Context(OpenSSL.SSL.TLS_CLIENT_METHOD)
    context.set_min_proto_version(OpenSSL.SSL.TLS1_2_VERSION)
    context.set_verify(OpenSSL.SSL.VERIFY_NONE)
    return context


def _install() -> None:
    with _lock:
        if not _installed:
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
