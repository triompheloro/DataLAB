# SPDX-License-Identifier: AGPL-3.0-or-later
"""Start the launcher: `python -m datalab_launcher`."""

import asyncio
import sys
from pathlib import Path

from datalab_common import config, logs, server, tls
from datalab_common.clock import SystemClock

from datalab_launcher.app import SERVICE, build
from datalab_launcher.runtime import Docker
from datalab_launcher.service import Launcher
from datalab_launcher.settings import LauncherSettings

log = logs.get_logger(__name__)


def check_callers(secrets_path: Path) -> list[str]:
    """Without the authority of its callers, the launcher would admit every service of the
    installation (T-LCH-02): it does not start."""
    if tls.files(secrets_path).callers.is_file():
        return []
    return ["tls/callers.pem: the authority of the launcher's callers is missing"]


async def _run(launcher: Launcher, settings: LauncherSettings) -> None:
    reaping = asyncio.create_task(launcher.reap_forever())
    try:
        await server.serve(build(launcher, settings), settings)
    finally:
        reaping.cancel()


def main() -> int:
    try:
        settings = config.load(LauncherSettings)
    except config.ConfigurationError as error:
        print(f"DataLab {SERVICE} cannot start: invalid configuration", file=sys.stderr)
        for problem in error.problems:
            print(f"  {problem}", file=sys.stderr)
        return 2
    logs.configure(SERVICE, settings.log_level)
    if problems := check_callers(settings.secrets_path):
        for problem in problems:
            log.error("service.start_failed", problem)
        return 1
    if settings.runtime == "development":
        log.warning(
            "sandbox.development_mode",
            "WARNING: sandboxes run without gVisor (development mode): weaker isolation, "
            "not for production",
        )
    launcher = Launcher(Docker(settings.socket), settings, SystemClock())
    asyncio.run(_run(launcher, settings))
    return 0


if __name__ == "__main__":
    sys.exit(main())
