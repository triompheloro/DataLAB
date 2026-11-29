# SPDX-License-Identifier: AGPL-3.0-or-later
"""Container health check: `python -m datalab_launcher.healthcheck` exits 0 when `/readyz` answers
200, called over TLS with the probe's certificate of the callers' authority."""

# datalab: internal-network — the service's own /readyz, inside its container
import http.client
import sys

from datalab_common import config, tls


def main() -> int:
    try:
        settings = config.load(config.ServiceSettings)
        context = tls.client_context(settings.secrets_path, f"{tls.FOLDER}/probe")
    except config.ConfigurationError, OSError:
        return 2
    # The certificate names the service, not the loopback address it is reached on here.
    context.check_hostname = False
    try:
        connection = http.client.HTTPSConnection(
            "127.0.0.1", settings.http_port, timeout=5, context=context
        )
        connection.request("GET", "/readyz")
        return 0 if connection.getresponse().status == 200 else 1
    except OSError:
        return 1


if __name__ == "__main__":
    sys.exit(main())
