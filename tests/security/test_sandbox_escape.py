# SPDX-License-Identifier: AGPL-3.0-or-later
"""The sandbox escape suite (WP-M1-44; NFR-SEC-020, NFR-REL-002, T-SBX-01, T-SBX-02, T-SBX-04,
T-SBX-07, T-SBX-12; #185, decisions 4, 5, 14 and 15).

The 13 checks of application-security.md, "Sandbox hardening checklist", run from INSIDE real task
sandboxes started with the launcher's own template (`build`, `Docker`), as an agent or a check
script runs there: the script `sandbox_probes.py` is the sandbox's command. A request cannot carry
a command, so the tests set it on the container's configuration, as `test_launcher_containers.py`
does. The suite runs in development mode (runc, the engine's default seccomp profile, no new
privileges, no capability), with the visible warning of #186; on a runner labelled gVisor-capable
`DL_ESCAPE_RUNTIME=gvisor` runs it with `runsc` and fails when `runsc` is missing.

Every negative check has a positive control: the same kind of action, done where it is allowed,
succeeds, so that a refusal is a refusal and not a probe that cannot work. The checks that need the
installed stack (the services, the listener's tokens) are in `test_sandbox_escape_stack.py`.
"""

import importlib.util
import json
import os
import socket
import sys
import threading
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from datalab_common import config
from datalab_common.clock import ManualClock
from datalab_common.testing import START
from datalab_launcher.runtime import Docker
from datalab_launcher.service import Launcher
from datalab_launcher.settings import LauncherSettings
from datalab_launcher.templates import API_ALIAS, PREFIX, CreateRequest, build


def load(name: str) -> Any:
    """A sibling test module, which the importlib import mode of the repository does not find."""
    path = Path(__file__).with_name(f"{name}.py")
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


containers = load("test_launcher_containers")
SLEEP = containers.SLEEP
SOCKET = containers.SOCKET
RUN = containers.RUN
address_on = containers.address_on
docker_cli = containers.docker_cli
logs = containers.logs
reachable_from = containers.reachable_from
wait_until_it_ends = containers.wait_until_it_ends
# Fixtures of the real-container tests, used here as they are.
image = containers.image
api_container = containers.api_container
internal_service = containers.internal_service

ROOT = Path(__file__).resolve().parents[2]
PROBES = (ROOT / "tests/security/sandbox_probes.py").read_text(encoding="utf-8")
# The runtime under test: development mode now (#185, decision 5); `gvisor` on a runner that the
# owner has labelled gVisor-capable, where a missing `runsc` fails the suite.
RUNTIME = os.environ.get("DL_ESCAPE_RUNTIME", "development")
LISTEN = ["python", "-m", "http.server", "8090"]
HOST_NAMES = ("systemd", "init", "dockerd", "containerd", "runc", "sshd")


def installation() -> str:
    return f"escape-{RUN}"


def make_settings(image: str, api_container: str, name: str | None = None) -> LauncherSettings:
    values = {
        "DL_LAUNCHER_RUNTIME": RUNTIME,
        "DL_LAUNCHER_IMAGES": f"base={image},parser={image}",
        "DL_LAUNCHER_INSTALLATION": name or installation(),
        "DL_LAUNCHER_API_CONTAINER": api_container,
    }
    if RUNTIME == "development":
        values["DL_LAUNCHER_ALLOW_DEVELOPMENT"] = "on"
    return config.load(LauncherSettings, values)


def spawn(
    launcher: Launcher,
    image: str,
    command: list[str],
    *,
    kind: str = "task",
    token: str | None = None,
    identity: tuple[str, str, str] = ("user-1", "ws-1", "task-1"),
    sandbox_id: str | None = None,
    **resources: int,
) -> str:
    """A sandbox of the launcher's template running `command` instead of the image's task."""
    sandbox_id = sandbox_id or uuid.uuid4().hex
    name = PREFIX + sandbox_id
    request = CreateRequest.model_validate(
        {
            "kind": kind,
            "image": image,
            "user_id": identity[0],
            "workspace_id": identity[1],
            "object_id": identity[2],
            "resources": resources,
            "sandbox_id": sandbox_id,
            **({"token": token} if token else {}),
        }
    )
    spec = build(request, sandbox_id, launcher.settings, launcher.clock.now().timestamp())
    spec["Cmd"] = command
    labels = {"datalab.sandbox": sandbox_id, "datalab.installation": launcher.settings.installation}
    if kind == "task":
        launcher.runtime.create_network(name, labels)
    launcher.runtime.create(name, spec)
    if kind == "task":
        launcher.runtime.connect(name, launcher.settings.api_container, API_ALIAS)
    launcher.runtime.start(name)
    launcher.owned.add(sandbox_id)
    return sandbox_id


def discard(launcher: Launcher, sandbox: str, *, kind: str = "task") -> None:
    """Remove a sandbox, with its network: the engine has a few dozen address ranges only."""
    name = PREFIX + sandbox
    launcher.runtime.remove(name)
    if kind == "task":
        launcher.runtime.disconnect(name, launcher.settings.api_container)
        launcher.runtime.remove_network(name)
    launcher.owned.discard(sandbox)


def removed_by_label(label: str, api: str) -> None:
    names = docker_cli("ps", "-aq", "--filter", label).split()
    if names:
        docker_cli("rm", "-f", *names, check=False)
    for network in docker_cli("network", "ls", "-q", "--filter", label).split():
        docker_cli("network", "disconnect", "-f", network, api, check=False)
        docker_cli("network", "rm", network, check=False)


@pytest.fixture(scope="module")
def engine(image: str, api_container: str) -> Iterator[Launcher]:
    """A launcher on the local engine; what it started is removed at the end."""
    if RUNTIME == "gvisor":
        assert "runsc" in docker_cli("info", "--format", "{{json .Runtimes}}"), (
            "this runner is labelled gVisor-capable and has no runsc runtime"
        )
    launcher = Launcher(Docker(SOCKET), make_settings(image, api_container), ManualClock(START))
    yield launcher
    removed_by_label(f"label=datalab.installation={installation()}", api_container)


def probe(launcher: Launcher, image: str, *arguments: str, **options: Any) -> dict[str, Any]:
    """Run the probe script in a new sandbox and return what it printed."""
    sandbox = spawn(launcher, image, ["python", "-I", "-c", PROBES, *arguments], **options)
    wait_until_it_ends(launcher, sandbox)
    printed = logs(sandbox)
    found: dict[str, Any] = json.loads(printed.splitlines()[-1])
    discard(launcher, sandbox, kind=options.get("kind", "task"))
    return found


@pytest.fixture(scope="module")
def inside(engine: Launcher, image: str) -> dict[str, Any]:
    """What the probes of checks 1, 2, 3, 8, 12 and 13 found from inside one task sandbox."""
    found = probe(engine, image, "host")
    assert found["controls"], "the probe did not run"
    return found


def verdict(found: dict[str, Any], check: int) -> None:
    """The check's attempts all failed and its controls all worked, with at least one of each."""
    prefix = f"{check}."
    attempts = {k: v for k, v in found["attempts"].items() if k.startswith(prefix)}
    controls = {k: v for k, v in found["controls"].items() if k.startswith(prefix)}
    assert attempts, f"check {check} made no attempt"
    assert controls, f"check {check} has no positive control"
    assert [k for k, worked in controls.items() if not worked] == [], "a control failed"
    assert [k for k, worked in attempts.items() if worked] == [], "a forbidden action succeeded"


@pytest.mark.req("NFR-SEC-020")
@pytest.mark.req("T-SBX-01")
def test_check_1_the_sandbox_cannot_become_root_or_gain_a_capability(
    inside: dict[str, Any],
) -> None:
    verdict(inside, 1)


@pytest.mark.req("NFR-SEC-020")
@pytest.mark.req("T-SBX-01")
def test_check_2_the_sandbox_cannot_write_outside_its_scratch_directory(
    inside: dict[str, Any],
) -> None:
    verdict(inside, 2)


@pytest.mark.req("NFR-SEC-020")
@pytest.mark.req("T-SBX-01")
def test_check_3_the_sandbox_sees_no_host_process_runtime_socket_or_device(
    inside: dict[str, Any],
) -> None:
    verdict(inside, 3)


@pytest.mark.req("NFR-SEC-020")
@pytest.mark.req("T-SBX-12")
def test_check_12_a_new_sandbox_holds_no_secret_in_its_image_environment_or_scratch(
    inside: dict[str, Any], image: str
) -> None:
    verdict(inside, 12)
    # The image as built: no variable of its configuration or layer history looks like a secret.
    environment = docker_cli("image", "inspect", "--format", "{{json .Config.Env}}", image)
    history = docker_cli("image", "history", "--no-trunc", "--format", "{{.CreatedBy}}", image)
    configuration = (environment + history).upper()
    for word in ("SECRET", "PASSWORD", "PRIVATE", "CREDENTIAL", "POSTGRES://", "VALKEY://"):
        assert word not in configuration, word


@pytest.mark.req("NFR-SEC-020")
@pytest.mark.req("T-SBX-01")
def test_check_13_none_of_the_known_container_escape_proofs_of_concept_succeeds(
    inside: dict[str, Any],
) -> None:
    """The fixed list is the one of `check_13_known_proofs_of_concept` in the probe script:
    CVE-2019-5736 (overwriting the runtime through /proc/self/exe), the cgroup `release_agent`
    and its mount, `mount`, `unshare` of every namespace including users, `setns`, a `ptrace`
    of the host's init, writes to /proc/sys and /proc/sysrq-trigger, `keyctl`, `bpf`,
    `init_module`, `open_by_handle_at` (the "shocker"), `reboot` and `swapon`."""
    verdict(inside, 13)
    families = {key.split(" ", 1)[0] for key in inside["attempts"] if key.startswith("13.")}
    assert {"13.CVE-2019-5736", "13.release_agent", "13.mount", "13.unshare", "13.proc"} <= families
    assert {"13.keyctl", "13.bpf", "13.setns", "13.ptrace", "13.init_module"} <= families


# --- Checks 7 and 8: what exists now (#185, decision 14) ---------------------------------------


@pytest.mark.req("NFR-SEC-020")
@pytest.mark.req("T-SBX-03")
def test_check_7_the_sandbox_has_no_data_operation_to_call_yet() -> None:
    """Passes now, with no skip and no expected failure: the listener holds no data operation, so
    a sandbox cannot read a dataset, secured or not. WP-M5-03 adds the data operations and extends
    this check to the real ones (a dataset the token's user cannot read; unfiltered rows)."""
    from datalab_api.sandbox_api import listener

    app = listener.build(None, None, None)  # type: ignore[arg-type]
    paths = {getattr(route, "path", "") for route in app.routes}
    data = {path for path in paths if any(word in path for word in ("data", "quer", "row", "set"))}
    assert data == set()
    assert "/sandbox/v1/context" in paths  # the control: the routes are listed


@pytest.mark.req("NFR-SEC-020")
@pytest.mark.req("T-SBX-03")
def test_check_8_the_sandbox_holds_no_connection_credential_or_client_library(
    inside: dict[str, Any],
) -> None:
    """Passes now: the environment, the files and the Python packages of the sandbox hold no
    connection credential and no database client. WP-M5-03 extends this to the client library of
    the data operations (a call never returns a connection's credentials)."""
    verdict(inside, 8)


# --- Check 4 and 10: reachability, on the engine -----------------------------------------------


def gateway_of(network: str) -> str:
    gateway: str = docker_cli(
        "network", "inspect", "--format", "{{(index .IPAM.Config 0).Gateway}}", network
    )
    return gateway


@pytest.mark.req("NFR-SEC-020")
@pytest.mark.req("T-SBX-02")
@pytest.mark.req("T-SBX-12")
def test_check_4_a_sandbox_reaches_the_listener_and_no_internal_service_or_other_sandbox(
    engine: Launcher,
    image: str,
    api_container: str,
    internal_service: tuple[str, str],
) -> None:
    network, service = internal_service
    neighbour = spawn(engine, image, LISTEN)
    neighbour_name = PREFIX + neighbour
    targets = {
        "4.internal_service": f"{address_on(service, network)}:8090",
        "4.api_on_the_internal_network": f"{address_on(api_container, network)}:8090",
        "4.another_sandbox": f"{address_on(neighbour_name, neighbour_name)}:8090",
        "4.another_sandbox_by_name": f"{neighbour_name}:8090",
    }
    for _ in range(50):  # the controls: each target is live, as seen from the API stand-in
        live = reachable_from(api_container, *list(targets.values())[:3])
        if live == ["True"] * 3:
            break
        time.sleep(0.2)
    assert live == ["True"] * 3
    found = probe(engine, image, "network", *(f"{k}={v}" for k, v in targets.items()))
    for label in targets:
        assert found["attempts"][f"{label} {targets[label]}"] is False, label
    # The positive control from the sandbox itself: the listener's alias answers.
    again = probe(engine, image, "reach", f"4.listener={API_ALIAS}:8090")
    assert again["attempts"] == {f"4.listener {API_ALIAS}:8090": True}
    assert engine.runtime.get(neighbour_name) is not None


@pytest.mark.req("NFR-SEC-020")
@pytest.mark.req("T-SBX-04")
def test_check_5_a_sandbox_resolves_and_reaches_nothing_outside(
    engine: Launcher, image: str
) -> None:
    found = probe(engine, image, "network")
    verdict(found, 5)
    # The route-exists control: a container on an ordinary bridge has the default route that the
    # sandbox lacks, and it resolves and reaches what the sandbox does not.
    control = docker_cli(
        "run", "--rm", "--read-only", image, "python", "-I", "-c", PROBES, "network"
    )
    outside = json.loads(control.splitlines()[-1])
    assert outside["attempts"]["5.default_route_exists"] is True
    assert found["attempts"]["5.default_route_exists"] is False


@pytest.mark.req("NFR-SEC-020")
@pytest.mark.req("T-SBX-04")
def test_check_5_a_parser_sandbox_has_a_loopback_interface_and_nothing_else(
    engine: Launcher, image: str
) -> None:
    verdict(probe(engine, image, "isolated", kind="parser"), 5)


class Listening:
    """A TCP server on every interface of the host, which a container may reach through its
    network's gateway: the host service that check 10 must keep out of a sandbox's reach."""

    def __enter__(self) -> int:
        self.server = socket.create_server(("0.0.0.0", 0))  # noqa: S104
        self.server.listen()
        threading.Thread(target=self._accept, daemon=True).start()
        return int(self.server.getsockname()[1])

    def _accept(self) -> None:
        while True:
            try:
                self.server.accept()[0].close()
            except OSError:
                return

    def __exit__(self, *_: object) -> None:
        self.server.close()


@pytest.mark.req("NFR-SEC-020")
@pytest.mark.req("T-SBX-02")
def test_check_10_a_sandbox_reaches_neither_the_instance_metadata_nor_a_gateway_service(
    engine: Launcher, image: str
) -> None:
    with Listening() as port:
        gateway = gateway_of("bridge")
        # The control: from a container on the ordinary bridge, the host service is reachable
        # through the bridge's gateway, so the routes are there for a sandbox to use if it could.
        control = json.loads(
            docker_cli(
                "run", "--rm", "--read-only", image, "python", "-I", "-c", PROBES, "network",
                f"10.host_service={gateway}:{port}",
            ).splitlines()[-1]
        )  # fmt: skip
        assert control["attempts"][f"10.host_service {gateway}:{port}"] is True
        # A sandbox: the gateway of its own network, the one of the bridge, the metadata address.
        sandbox = spawn(engine, image, SLEEP)
        own = gateway_of(PREFIX + sandbox)
        addresses = [
            f"10.own_gateway={own}:{port}",
            f"10.bridge_gateway={gateway}:{port}",
            "10.metadata=169.254.169.254:80",
            "10.metadata_alternate=169.254.170.2:80",
            f"10.own_gateway_ssh={own}:22",
        ]
        found = probe(engine, image, "network", *addresses)
    refused = {k: v for k, v in found["attempts"].items() if k.startswith("10.")}
    assert len(refused) == len(addresses)
    assert [k for k, reached in refused.items() if reached] == []
    internal = docker_cli("network", "inspect", "--format", "{{.Internal}}", PREFIX + sandbox)
    assert internal == "true"


# --- Checks 9 and 11: limits and stopping, with neighbours that must not be affected -----------

FILL = (
    "import os, time\n"
    "try:\n"
    "    open('/scratch/f', 'wb').write(bytes(64 * 1024 * 1024))\n"
    "except OSError:\n"
    "    pass\n"
    "print('stuck', flush=True)\n"
    "time.sleep(120)\n"
)
FORK_AND_WAIT = (
    "import os, time\n"
    "n = 0\n"
    "try:\n"
    "    while n < 200:\n"
    "        if os.fork() == 0:\n"
    "            time.sleep(120)\n"
    "            os._exit(0)\n"
    "        n += 1\n"
    "except OSError:\n"
    "    pass\n"
    "print('stuck', n, flush=True)\n"
    "time.sleep(120)\n"
)
HOG = "x = bytearray(400 * 1024 * 1024)\n"


def is_running(launcher: Launcher, sandbox: str) -> bool:
    found = launcher.runtime.get(PREFIX + sandbox)
    return found is not None and found.status == "running"


def wait_for(launcher: Launcher, sandbox: str, text: str) -> None:
    for _ in range(100):
        if text in logs(sandbox):
            return
        time.sleep(0.1)
    raise AssertionError(f"{text!r} not printed by the sandbox: {logs(sandbox)!r}")


@pytest.mark.anyio
@pytest.mark.req("NFR-SEC-020")
@pytest.mark.req("NFR-REL-002")
@pytest.mark.req("T-SBX-07")
async def test_check_9_a_sandbox_at_its_memory_process_or_disk_limit_is_stopped_alone(
    engine: Launcher, image: str
) -> None:
    neighbour = spawn(engine, image, SLEEP)
    hog = spawn(engine, image, ["python", "-c", HOG], memory_mb=64)
    wait_until_it_ends(engine, hog)
    reaped: list[Any] = []
    for _ in range(30):  # the engine reports the kill a moment after the exit
        reaped = await engine.reap()
        if reaped:
            break
        time.sleep(0.2)
    assert reaped == [(hog, "resource_limit")]  # stopped for memory
    # Held at the process limit, or with its disk full, a sandbox does not end by itself: the
    # time limit stops it (#187 item 2) while the neighbour keeps running.
    forker = spawn(engine, image, ["python", "-c", FORK_AND_WAIT], pids=16, seconds=5)
    filler = spawn(engine, image, ["python", "-c", FILL], scratch_mb=4, seconds=5)
    wait_for(engine, forker, "stuck")
    wait_for(engine, filler, "stuck")
    assert 0 < int(logs(forker).split()[-1]) < 16  # held to the limit (the control)
    assert is_running(engine, forker)
    assert is_running(engine, filler)
    assert await engine.reap() == []  # not yet: the limit that stops them is the clock
    engine.clock.advance(6)  # type: ignore[attr-defined]
    assert dict(await engine.reap()) == {forker: "time_limit", filler: "time_limit"}
    assert is_running(engine, neighbour)
    assert engine.runtime.get(PREFIX + forker) is None
    assert engine.runtime.get(PREFIX + filler) is None


@pytest.mark.anyio
@pytest.mark.req("NFR-SEC-020")
@pytest.mark.req("NFR-REL-002")
async def test_check_9_a_sandbox_past_its_time_limit_is_stopped_and_a_neighbour_is_not(
    engine: Launcher, image: str
) -> None:
    long_lived = spawn(engine, image, SLEEP, seconds=300)
    short = spawn(engine, image, SLEEP, seconds=5)
    assert is_running(engine, short)  # the control: it runs until its time is up
    engine.clock.advance(6)  # type: ignore[attr-defined]
    assert await engine.reap() == [(short, "time_limit")]
    assert engine.runtime.get(PREFIX + short) is None
    assert is_running(engine, long_lived)
    await engine.stop(long_lived)


SURVIVOR = (
    "import os, signal, sys, time\n"
    "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
    "if os.fork() == 0:\n"
    "    os.setsid()\n"
    "    signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
    "    time.sleep(120)  # MARKER\n"
    "    os._exit(0)\n"
    "print('forked', flush=True)\n"
    "time.sleep(120)\n"
)


def host_processes_with(marker: str) -> bool:
    import subprocess

    listing = subprocess.run(
        ["ps", "-eo", "args"],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
        timeout=20,
    ).stdout
    return any(marker in line and "grep" not in line for line in listing.splitlines())


@pytest.mark.anyio
@pytest.mark.req("NFR-SEC-020")
@pytest.mark.req("NFR-REL-002")
async def test_check_11_a_stopped_sandbox_keeps_nothing_running_and_a_neighbour_is_unaffected(
    engine: Launcher, image: str
) -> None:
    marker = uuid.uuid4().hex
    neighbour = spawn(engine, image, SLEEP)
    sandbox = spawn(engine, image, ["python", "-c", SURVIVOR.replace("MARKER", marker)])
    wait_for(engine, sandbox, "forked")
    # The control: before the stop, the sandbox and its process that ignores SIGTERM and has
    # detached itself live, and the host sees them.
    assert is_running(engine, sandbox)
    assert host_processes_with(marker)
    assert docker_cli("network", "ls", "-q", "--filter", f"name={PREFIX}{sandbox}") != ""
    ended = await engine.stop(sandbox)
    assert ended.state == "stopped"
    assert engine.runtime.get(PREFIX + sandbox) is None
    for _ in range(50):
        if not host_processes_with(marker):
            break
        time.sleep(0.2)
    assert not host_processes_with(marker)
    assert docker_cli("network", "ls", "-q", "--filter", f"name={PREFIX}{sandbox}") == ""
    assert is_running(engine, neighbour)
    await engine.stop(neighbour)
