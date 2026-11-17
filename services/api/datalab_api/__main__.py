# SPDX-License-Identifier: AGPL-3.0-or-later
"""Start the API service: `python -m datalab_api`."""

import asyncio
import sys

from datalab_common import config, logs, server

from datalab_api.app import SERVICE, build
from datalab_api.settings import ApiSettings


def main() -> int:
    try:
        settings = config.load(ApiSettings)
    except config.ConfigurationError as error:
        # Logging is not configured yet: the level is part of what failed.
        print(f"DataLab {SERVICE} cannot start: invalid configuration", file=sys.stderr)
        for problem in error.problems:
            print(f"  {problem}", file=sys.stderr)
        return 2
    logs.configure(SERVICE, settings.log_level)
    try:
        app = build(settings)
    except OSError as error:
        logs.get_logger(__name__).error(
            "service.start_failed", "The storage volume cannot be prepared", error=error
        )
        return 1
    asyncio.run(server.serve(app, settings))
    return 0


if __name__ == "__main__":
    sys.exit(main())
