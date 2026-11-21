# SPDX-License-Identifier: AGPL-3.0-or-later
"""Container health check: `python -m datalab_api.healthcheck` exits 0 when `/readyz` answers 200.

It calls the service inside its own container as any DataLab client would: over TLS with the
service's certificate when internal TLS is on.
"""

# datalab: internal-network — the service's own /readyz, inside its container
import http.client
import sys

from datalab_common import config, tls


def main() -> int:
    try:
        settings = config.load(config.ServiceSettings)
    except config.ConfigurationError:
        return 2
    try:
        if settings.internal_tls:
            # The probe's certificate when the service accepts only its callers' authority.
            probe = settings.secrets_path / tls.FOLDER / "probe"
            identity = f"{tls.FOLDER}/probe" if probe.is_dir() else tls.FOLDER
            context = tls.client_context(settings.secrets_path, identity)
            # The certificate names the service, not the loopback address it is reached on here.
            context.check_hostname = False
            connection: http.client.HTTPConnection = http.client.HTTPSConnection(
                "127.0.0.1", settings.http_port, timeout=5, context=context
            )
        else:
            connection = http.client.HTTPConnection("127.0.0.1", settings.http_port, timeout=5)
        connection.request("GET", "/readyz")
        status = connection.getresponse().status
    except OSError:
        return 1
    return 0 if status == 200 else 1


if __name__ == "__main__":
    sys.exit(main())
