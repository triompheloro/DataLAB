# SPDX-License-Identifier: AGPL-3.0-or-later
"""The sandbox escape suite on the installed stack (WP-M1-44; NFR-SEC-020, NFR-SEC-021, T-SBX-02,
T-SBX-03; #185, decisions 6, 14 and 15; #193 items 13, 14 and 15).

Sandboxes are started with the launcher's template beside the real stack, with the real API
service connected to their networks as it is for a task: the listener's checks (6 and 7) and the
reach of every internal service (check 4, acceptance criterion 2) are run from inside them.
"""

import json
import re
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import pytest
from datalab_common import config
from datalab_common.clock import ManualClock
from datalab_common.testing import START
from datalab_common.testing_stack import Stack
from datalab_launcher.runtime import Docker
from datalab_launcher.service import Launcher
from datalab_launcher.settings import LauncherSettings
from datalab_launcher.templates import API_ALIAS, PREFIX
from test_launcher_containers import SOCKET, docker_cli, logs, reachable_from, wait_until_it_ends
from test_sandbox_escape import PROBES, removed_by_label, spawn, verdict

# Run inside the API container, as the service does: tokens for sandboxes, one of them expired.
MINT = r"""
import json, sys, uuid
from datetime import timedelta
from datalab_api.auth import service as auth
from datalab_api.sandbox_api import tokens
from datalab_api.sandbox_api.schemas import Subject
from datalab_api.settings import ApiSettings
from datalab_common import config
from datalab_common.clock import SystemClock

settings = config.load(ApiSettings)
keys = auth.signed.SigningKeys.load(settings.secrets_path)
issuer = f"https://{settings.hostname}"
user, workspace, thing = (uuid.UUID(value) for value in sys.argv[1:4])
first, second = sys.argv[4:6]
now = SystemClock().now()

def issue(sandbox, at):
    return tokens.issue(keys, issuer, Subject(user, workspace, thing, sandbox), at)

print(json.dumps({
    "valid": issue(first, now),
    "other": issue(second, now),
    "expired": issue(first, now - timedelta(hours=1)),
}))
"""
SLEEPING = ["python", "-c", "import time; time.sleep(120)"]
# The ports of each service of the stack that a sandbox must not reach. The services' own default
# ports: 8000 and 9100 for the HTTP and metrics of the API and the launcher.
SERVICE_PORTS = {
    "postgres": [5432],
    "valkey": [6379],
    "launcher": [8000, 9100],
    "sync": [8081, 9101],
    "gateway": [443, 80],
    "api": [8000, 9100],
    "keycloak": [8080, 8443, 9000],
}
# Services the control must find live: the others (the identity server) run in some installs only.
REQUIRED = {"postgres", "valkey", "launcher", "api", "gateway"}


@dataclass(frozen=True)
class Installed:
    launcher: Launcher
    image: str
    listener: str
    addresses: dict[str, str]
    api: str


def internal_addresses(stack: Stack) -> dict[str, str]:
    """The address of each service of the stack on the stack's internal network."""
    found = stack.docker(
        "ps",
        "--filter",
        f"label=com.docker.compose.project={stack.project}",
        "--format",
        '{{.Names}} {{.Label "com.docker.compose.service"}}',
    ).stdout.splitlines()
    network = f"{stack.project}_internal"
    addresses = {}
    for line in found:
        name, service = line.split()
        address = stack.docker(
            "inspect",
            "--format",
            f'{{{{(index .NetworkSettings.Networks "{network}").IPAddress}}}}',
            name,
        ).stdout.strip()
        if address:
            addresses[service] = address
    return addresses


@pytest.fixture(scope="module")
def installed(stack: Stack) -> Iterator[Installed]:
    configuration = stack.env_file.read_text(encoding="utf-8")
    match = re.search(r"^DL_LAUNCHER_IMAGES=base=(sha256:[0-9a-f]{64})", configuration, re.M)
    assert match, "the install wrote no sandbox image"
    image = match.group(1)
    api = f"{stack.project}-api-1"
    settings = config.load(
        LauncherSettings,
        {
            "DL_LAUNCHER_RUNTIME": "development",
            "DL_LAUNCHER_ALLOW_DEVELOPMENT": "on",
            "DL_LAUNCHER_IMAGES": f"base={image},parser={image}",
            # Not the stack's own installation label: its launcher would reap these as strangers.
            "DL_LAUNCHER_INSTALLATION": f"{stack.project}-escape",
            "DL_LAUNCHER_API_CONTAINER": api,
        },
    )
    launcher = Launcher(Docker(SOCKET), settings, ManualClock(START))
    yield Installed(
        launcher,
        image,
        f"http://{API_ALIAS}:{settings.listener_port}",
        internal_addresses(stack),
        api,
    )
    removed_by_label(f"label=datalab.installation={settings.installation}")


@pytest.fixture(scope="module")
def listener_run(stack: Stack, installed: Installed) -> dict[str, Any]:
    """Checks 6 and 7 from inside a sandbox that holds a valid token, with a live neighbour whose
    token, and an expired token of the first, it also holds."""
    user, workspace, thing = (str(uuid.uuid4()) for _ in range(3))
    first, second = uuid.uuid4().hex, uuid.uuid4().hex
    minted = stack.compose(
        "exec", "-T", "api", "python", "-c", MINT, user, workspace, thing, first, second
    )
    tokens = json.loads(minted.stdout.strip().splitlines()[-1])
    identity = (user, workspace, thing)
    launcher = installed.launcher
    # Both sandboxes live for the listener: it asks the launcher for each, as for any caller.
    spawn(
        launcher,
        installed.image,
        SLEEPING,
        token=tokens["other"],
        identity=identity,
        sandbox_id=second,
    )
    sandbox = spawn(
        launcher, installed.image,
        ["python", "-I", "-c", PROBES, "listener", installed.listener,
         tokens["valid"], tokens["other"], tokens["expired"]],
        token=tokens["valid"], identity=identity, sandbox_id=first,
    )  # fmt: skip
    wait_until_it_ends(launcher, sandbox)
    return json.loads(logs(sandbox).splitlines()[-1])  # type: ignore[no-any-return]


@pytest.mark.req("NFR-SEC-020")
@pytest.mark.req("NFR-SEC-021")
@pytest.mark.req("T-SBX-03")
def test_check_6_the_listener_refuses_no_token_an_expired_token_and_another_sandboxs_token(
    listener_run: dict[str, Any],
) -> None:
    verdict(listener_run, 6)


@pytest.mark.req("NFR-SEC-020")
@pytest.mark.req("T-SBX-03")
def test_check_7_the_listener_serves_no_data_operation_to_a_sandbox_with_a_valid_token(
    listener_run: dict[str, Any],
) -> None:
    """Passes now (#185, decision 14): the listener serves the context and nothing else, so no
    dataset can be read. WP-M5-03 adds the data operations and extends this check to them."""
    verdict(listener_run, 7)


def live_targets(stack: Stack, installed: Installed) -> tuple[dict[str, str], dict[str, str]]:
    """The service addresses with a port: those a control from the API container finds live, and
    the labels of the ones that were not."""
    wanted = {
        f"4.{service}_{port}": f"{address}:{port}"
        for service, address in installed.addresses.items()
        for port in SERVICE_PORTS.get(service, [])
    }
    reached = reachable_from(installed.api, *wanted.values())
    live = {
        label: target
        for (label, target), up in zip(wanted.items(), reached, strict=True)
        if up == "True"
    }
    return live, {label: target for label, target in wanted.items() if label not in live}


@pytest.mark.req("NFR-SEC-020")
@pytest.mark.req("T-SBX-02")
def test_ac2_a_sandbox_reaches_the_listener_and_no_service_of_the_installed_stack(
    stack: Stack, installed: Installed
) -> None:
    live, _ = live_targets(stack, installed)
    # The controls: the services the suite is about are up and answer from the API container, which
    # is on the same internal network, so a refusal below is not an absent server.
    assert {key.split("_")[0].removeprefix("4.") for key in live} >= REQUIRED
    targets = dict(live)
    # The API's own main and metrics ports, as the sandbox sees them: its alias on its network
    # (#193 item 14); and the metadata address.
    targets["4.api_main_by_alias"] = f"{API_ALIAS}:8000"
    targets["4.api_metrics_by_alias"] = f"{API_ALIAS}:9100"
    targets["4.metadata"] = "169.254.169.254:80"
    found = run_in_sandbox(
        installed, "network", *(f"{label}={target}" for label, target in targets.items())
    )
    reached = [
        key for key, answered in found["attempts"].items() if key.startswith("4.") and answered
    ]
    assert reached == []
    assert len([key for key in found["attempts"] if key.startswith("4.")]) == len(targets)
    # The positive control from the same kind of sandbox: the listener is reached.
    answer = run_in_sandbox(installed, "reach", f"4.listener={API_ALIAS}:8090")
    assert answer["attempts"] == {f"4.listener {API_ALIAS}:8090": True}


def run_in_sandbox(installed: Installed, *arguments: str) -> dict[str, Any]:
    sandbox = spawn(installed.launcher, installed.image, ["python", "-I", "-c", PROBES, *arguments])
    wait_until_it_ends(installed.launcher, sandbox)
    found: dict[str, Any] = json.loads(logs(sandbox).splitlines()[-1])
    docker_cli("rm", "-f", PREFIX + sandbox, check=False)
    return found
