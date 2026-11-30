# SPDX-License-Identifier: AGPL-3.0-or-later
"""A pytest fixture giving tests an installed DataLab stack (tests/operations, tests/security).

The session installs the stack once with the operator tool, as an operator would, under its own
Compose project and configuration file, and removes it with its volumes at the end. It needs
Docker Engine with the Compose plugin; without them the tests that ask for it fail.
"""

import dataclasses
import json
import os
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import pytest

PROJECT: Final = "datalab-test"
HOSTNAME: Final = "localhost"
# The API and sync images of a test install are built with the test-only `scratch` document kind
# (images/api and images/sync, build argument DL_TEST_KINDS), until a real kind exists (#158,
# decision 20). An operator's install never sets it, so the production build serves no kind.
TEST_KINDS: Final = {"DL_TEST_KINDS": "scratch"}


def docker_socket_group() -> str:
    try:
        return str(Path("/var/run/docker.sock").stat().st_gid)
    except OSError:
        return "0"


@dataclass(frozen=True)
class Stack:
    root: Path
    env_file: Path
    project: str = PROJECT
    install_output: str = ""

    @property
    def authority(self) -> Path:
        return self.env_file.parent / "datalab-authority.pem"

    def tool(self, *arguments: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        command = [
            sys.executable,
            str(self.root / "deploy/cli/datalab_operator.py"),
            "--env-file",
            str(self.env_file),
            "--project",
            self.project,
            *arguments,
        ]
        # The repository's own operator tool with fixed arguments.
        return subprocess.run(  # noqa: S603
            command,
            capture_output=True,
            text=True,
            check=check,
            env={**os.environ, **TEST_KINDS},
            timeout=900,
        )

    def compose(self, *arguments: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        command = [
            "docker",
            "compose",
            "--project-name",
            self.project,
            "--file",
            str(self.root / "deploy/compose/compose.yaml"),
            "--env-file",
            str(self.env_file),
            *arguments,
        ]
        # Every profile, so that commands such as `down` reach the identity server too.
        environment = {
            **os.environ,
            "DATALAB_ENV_FILE": str(self.env_file),
            "COMPOSE_PROFILES": "identity,sandbox",
            # The group of the runtime socket, which the launcher's container joins (as the
            # operator tool does), so that it recreates the same container the install made.
            "DL_DOCKER_GID": docker_socket_group(),
            **TEST_KINDS,
        }
        return subprocess.run(  # noqa: S603 - docker with fixed arguments
            command, capture_output=True, text=True, check=check, env=environment, timeout=900
        )

    def docker(
        self, *arguments: str, check: bool = True, stdin: str | None = None
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(  # noqa: S603 - docker with fixed arguments
            ["docker", *arguments],  # noqa: S607 - the docker command found on PATH
            capture_output=True,
            text=True,
            check=check,
            input=stdin,
            timeout=300,
        )

    def containers(self) -> list[dict[str, object]]:
        listed = self.compose("ps", "--all", "--format", "json").stdout
        return [json.loads(line) for line in listed.splitlines() if line.strip()]

    def secret(self, path: str) -> str:
        """A file of the secrets volume, read the way a service reads it."""
        return self.docker(
            "run",
            "--rm",
            "--network",
            "none",
            "--entrypoint",
            "cat",
            "-v",
            f"{self.project}_secrets:/run/secrets/datalab:ro",
            "datalab/api:dev",
            f"/run/secrets/datalab/{path}",
        ).stdout


STACK_SIGN_IN_LIMIT: Final = 10000


@pytest.fixture(scope="session")
def stack(
    request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[Stack]:
    root = Path(request.config.rootpath)
    installed = Stack(root=root, env_file=tmp_path_factory.mktemp("install") / "datalab.env")
    result = installed.tool("install", "--hostname", HOSTNAME, check=False)
    try:
        if result.returncode != 0:
            pytest.fail(f"datalab install failed:\n{result.stdout}\n{result.stderr}")
        # These tests sign in far more often than a person does: the sign-in limit is raised for
        # them. Its default is tested in tests/security/test_rate_limits.py.
        with installed.env_file.open("a", encoding="utf-8") as configuration:
            configuration.write(f"\nDL_RATE_LIMIT_SIGN_IN={STACK_SIGN_IN_LIMIT}\n")
            # No gVisor on the machines that run the tests: development mode, which the operator
            # allows explicitly, with a warning at every start (#185, decisions 5 and 8; #186).
            configuration.write(
                "DL_LAUNCHER_RUNTIME=development\nDL_LAUNCHER_ALLOW_DEVELOPMENT=on\n"
            )
        installed.compose("up", "--detach", "--wait", "api", "launcher")
        yield dataclasses.replace(installed, install_output=result.stdout)
    finally:
        installed.compose("down", "--volumes", "--remove-orphans", check=False)
