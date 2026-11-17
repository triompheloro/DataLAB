# SPDX-License-Identifier: AGPL-3.0-or-later
"""TLS between services (NFR-SEC-001; secrets-and-crypto.md, "TLS").

The installation's private authority issues each service a certificate, valid as server and as
client. The files are on the service's part of the secrets volume, in `tls/`: `ca.pem` (the
authority's root), `cert.pem` and `key.pem`. Clients verify the server's certificate and its
name. A server accepts only its expected callers: when `tls/callers.pem` exists, only
certificates of that authority (the API: the gateway and its own health probe), otherwise those
of the installation's authority.
"""

import ssl
from dataclasses import dataclass
from pathlib import Path
from typing import Final

FOLDER: Final = "tls"


@dataclass(frozen=True)
class Files:
    authority: Path
    certificate: Path
    key: Path
    callers: Path

    @property
    def accepted_callers(self) -> Path:
        """The authority whose certificates this service accepts from its clients."""
        return self.callers if self.callers.is_file() else self.authority


def files(secrets_path: Path, folder_name: str = FOLDER) -> Files:
    folder = secrets_path / folder_name
    return Files(
        folder / "ca.pem",
        folder / "cert.pem",
        folder / "key.pem",
        secrets_path / FOLDER / "callers.pem",
    )


def client_context(secrets_path: Path, identity: str = FOLDER) -> ssl.SSLContext:
    """TLS 1.3 to a DataLab service or PostgreSQL: server verified against the installation's
    authority, the certificate of `identity` (a folder under the secrets path) sent."""
    found = files(secrets_path, identity)
    authority = files(secrets_path).authority
    context = ssl.create_default_context(ssl.Purpose.SERVER_AUTH, cafile=str(authority))
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    context.load_cert_chain(str(found.certificate), str(found.key))
    return context
