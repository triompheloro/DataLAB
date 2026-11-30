# SPDX-License-Identifier: AGPL-3.0-or-later
"""Helpers of the launcher's tests: settings, requests and a runtime that holds containers in
memory (as `datalab_common.testing` does for the other services)."""

from typing import Any

import pytest
from datalab_common import config

from datalab_launcher.runtime import Container
from datalab_launcher.settings import LauncherSettings

BASE = "sha256:" + "a" * 64
PARSER = "sha256:" + "b" * 64
OTHER = "sha256:" + "c" * 64
WORKSPACE, USER, OBJECT = "ws-1", "user-1", "notebook-1"


def environment(**changes: str) -> dict[str, str]:
    return {
        "DL_LAUNCHER_RUNTIME": "development",
        "DL_LAUNCHER_ALLOW_DEVELOPMENT": "on",
        "DL_LAUNCHER_IMAGES": f"base={BASE},parser={PARSER}",
        **changes,
    }


def request_body(**changes: Any) -> dict[str, Any]:
    return {
        "kind": "task",
        "image": BASE,
        "workspace_id": WORKSPACE,
        "user_id": USER,
        "object_id": OBJECT,
        **changes,
    }


class FakeRuntime:
    """Containers in memory; a test sets `status`, `oom_killed` and the usage by hand."""

    def __init__(self) -> None:
        self.specs: dict[str, dict[str, Any]] = {}
        self.state: dict[str, dict[str, Any]] = {}

    def create(self, name: str, spec: dict[str, Any]) -> None:
        self.specs[name] = spec
        self.state[name] = {"status": "created", "oom": False, "cpu": 0.0, "memory": 0}

    def start(self, name: str) -> None:
        self.state[name]["status"] = "running"

    def get(self, name: str) -> Container | None:
        if name not in self.specs:
            return None
        found = self.state[name]
        return Container(name, found["status"], found["oom"], self.specs[name]["Labels"])

    def containers(self, label: str) -> list[Container]:
        return [c for name in self.specs if (c := self.get(name)) and label in c.labels]

    def usage(self, name: str) -> tuple[float, int]:
        return self.state[name]["cpu"], self.state[name]["memory"]

    def remove(self, name: str) -> None:
        self.specs.pop(name, None)
        self.state.pop(name, None)


@pytest.fixture
def settings() -> LauncherSettings:
    return config.load(LauncherSettings, environment())


@pytest.fixture
def runtime() -> FakeRuntime:
    return FakeRuntime()
