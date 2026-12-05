# SPDX-License-Identifier: AGPL-3.0-or-later
"""The installation time on one machine (NFR-OPS-001, "under 15 minutes"; WP-M1-24).

The session's stack fixture runs `install` once, from nothing but the images' build cache; the
time of that run is checked against the budget and recorded in target/operations/install-time.json
for the milestone report, with the machine it was measured on.
"""

import json
import os
import platform
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from datalab_common.testing_stack import Stack

BUDGET_SECONDS = 15 * 60
INSTALLS: list[float] = []  # seconds of each `install` of the session, in order
MEMORY_PAGES = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")


def time_installs() -> None:
    """Time every `install` of the session, including the one of the shared stack fixture.

    Done when this module is collected, which is before any fixture runs: the fixture is in
    another module (datalab_common.testing_stack) that this suite does not own.
    """
    original = Stack.tool
    if getattr(original, "timed", False):
        return

    def timed(self: Stack, *arguments: str, **options: Any) -> Any:
        started = time.monotonic()
        try:
            return original(self, *arguments, **options)
        finally:
            if arguments[:1] == ("install",):
                INSTALLS.append(time.monotonic() - started)

    timed.timed = True  # type: ignore[attr-defined]
    Stack.tool = timed  # type: ignore[method-assign]


time_installs()


def machine() -> dict[str, object]:
    model = ""
    cpuinfo = Path("/proc/cpuinfo")
    if cpuinfo.exists():
        names = [line for line in cpuinfo.read_text().splitlines() if line.startswith("model name")]
        model = names[0].split(":", 1)[1].strip() if names else ""
    return {
        "threads": os.cpu_count(),
        "memory_gib": round(MEMORY_PAGES / 2**30, 1),
        "cpu": model,
        "kernel": platform.release(),
        "docker": subprocess.run(
            ["docker", "version", "--format", "{{.Server.Version}}"],  # noqa: S607
            capture_output=True,
            text=True,
            check=False,
        ).stdout.strip(),
    }


@pytest.mark.req("NFR-OPS-001")
def test_the_installation_ends_within_fifteen_minutes_and_its_time_is_recorded(
    stack: Stack,
) -> None:
    assert INSTALLS, "the shared stack fixture ran no install"
    seconds = INSTALLS[0]
    record = {
        "installed_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "install_seconds": round(seconds, 1),
        "budget_seconds": BUDGET_SECONDS,
        "machine": machine(),
        "services": sorted(str(entry["Service"]) for entry in stack.containers()),
    }
    target = Path(__file__).resolve().parents[2] / "target/operations"
    target.mkdir(parents=True, exist_ok=True)
    (target / "install-time.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    assert seconds < BUDGET_SECONDS
