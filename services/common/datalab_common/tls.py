# SPDX-License-Identifier: AGPL-3.0-or-later
"""TLS between services (NFR-SEC-001; secrets-and-crypto.md, "TLS").

The installation's private authority issues each service a certificate, valid as server and as
client. The files are on the service's part of the secrets volume, in `tls/`: `ca.pem` (the
authority's root), `cert.pem` and `key.pem`. Servers require a client certificate from the same
authority; clients verify the server's certificate and its name.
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


def files(secrets_path: Path) -> Files:
    folder = secrets_path / FOLDER
    return Files(folder / "ca.pem", folder / "cert.pem", folder / "key.pem")


def client_context(secrets_path: Path) -> ssl.SSLContext:
    """TLS 1.3 to a DataLab service or PostgreSQL: server verified, client certificate sent."""
    found = files(secrets_path)
    context = ssl.create_default_context(ssl.Purpose.SERVER_AUTH, cafile=str(found.authority))
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    context.load_cert_chain(str(found.certificate), str(found.key))
    return context
