# SPDX-License-Identifier: AGPL-3.0-or-later
"""Helpers of the launcher's tests: settings, requests and a runtime that holds containers in
memory (as `datalab_common.testing` does for the other services)."""

from collections.abc import Sequence
from typing import Any

import pytest
from datalab_common import config

from datalab_launcher.runtime import Container, Network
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


def matching(labels: dict[str, str], filters: Sequence[str]) -> bool:
    """Whether `labels` satisfy every filter, each `key` or `key=value` (as the engine's do)."""
    for item in filters:
        key, _, wanted = item.partition("=")
        if key not in labels or (wanted and labels[key] != wanted):
            return False
    return True


class FakeRuntime:
    """Containers and networks in memory; a test sets `status`, `oom_killed`, `exit_code`, `output`
    and the usage by hand."""

    def __init__(self) -> None:
        self.specs: dict[str, dict[str, Any]] = {}
        self.state: dict[str, dict[str, Any]] = {}
        # Network name -> its labels and the containers connected, by alias.
        self.network_labels: dict[str, dict[str, str]] = {}
        self.attached: dict[str, dict[str, str]] = {}

    def create(self, name: str, spec: dict[str, Any]) -> None:
        self.specs[name] = spec
        self.state[name] = {
            "status": "created",
            "oom": False,
            "cpu": 0.0,
            "memory": 0,
            "exit_code": None,
            "output": "",
        }

    def start(self, name: str) -> None:
        self.state[name]["status"] = "running"

    def get(self, name: str) -> Container | None:
        if name not in self.specs:
            return None
        found = self.state[name]
        return Container(
            name,
            found["status"],
            found["oom"],
            self.specs[name]["Labels"],
            found.get("exit_code"),
            found.get("address", "172.20.0.2"),
        )

    def containers(self, labels: Sequence[str]) -> list[Container]:
        return [c for name in self.specs if (c := self.get(name)) and matching(c.labels, labels)]

    def usage(self, name: str) -> tuple[float, int]:
        return self.state[name]["cpu"], self.state[name]["memory"]

    def logs(self, name: str) -> str:
        return str(self.state[name].get("output", ""))

    def remove(self, name: str) -> None:
        self.specs.pop(name, None)
        self.state.pop(name, None)

    def create_network(self, name: str, labels: dict[str, str]) -> None:
        self.network_labels[name] = labels
        self.attached[name] = {}

    def networks(self, labels: Sequence[str]) -> list[Network]:
        return [
            Network(name, found)
            for name, found in self.network_labels.items()
            if matching(found, labels)
        ]

    def connect(self, network: str, container: str, alias: str) -> None:
        self.attached[network][container] = alias

    def disconnect(self, network: str, container: str) -> None:
        self.attached.get(network, {}).pop(container, None)

    def remove_network(self, name: str) -> None:
        self.network_labels.pop(name, None)
        self.attached.pop(name, None)


@pytest.fixture
def settings() -> LauncherSettings:
    return config.load(LauncherSettings, environment())


@pytest.fixture
def runtime() -> FakeRuntime:
    return FakeRuntime()
