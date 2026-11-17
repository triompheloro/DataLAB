# SPDX-License-Identifier: AGPL-3.0-or-later
"""Helpers for the tests of every service: a controlled clock and captured JSON log lines."""

import io
import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime

import pytest

from datalab_common import logs
from datalab_common.clock import Clock, ManualClock


class CapturedLogs:
    def __init__(self, stream: io.StringIO) -> None:
        self.stream = stream

    def raw(self) -> list[str]:
        return self.stream.getvalue().splitlines()

    def lines(self) -> list[dict[str, object]]:
        return [json.loads(line) for line in self.raw()]


@contextmanager
def capture_logs(service: str, level: str, clock: Clock | None = None) -> Iterator[CapturedLogs]:
    """Configure logging as a service does, into memory, and restore it afterwards."""
    stream = io.StringIO()
    root = logging.getLogger()
    saved = (list(root.handlers), root.level)
    try:
        logs.configure(service, level, clock=clock, stream=stream)
        yield CapturedLogs(stream)
    finally:
        root.handlers[:] = saved[0]
        root.setLevel(saved[1])


# Pytest fixtures, available to the tests of every service: the root conftest.py loads this
# module as a plugin.

START = datetime(2026, 11, 17, 9, 30, tzinfo=UTC)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def clock() -> ManualClock:
    """A clock at a fixed time, moved only by the test."""
    return ManualClock(START)


@pytest.fixture
def captured(clock: ManualClock) -> Iterator[CapturedLogs]:
    """The service's log lines, written at level debug with `clock`."""
    with capture_logs("test", "debug", clock) as captured:
        yield captured
