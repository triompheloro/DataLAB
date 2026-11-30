# SPDX-License-Identifier: AGPL-3.0-or-later
"""Real sandboxes started by the launcher on the local container engine, in development mode
(runc, default seccomp profile) as #185 decision 5 says: the limits stop the sandbox, a restart
removes what has no owner (WP-M1-23, criteria 4 and 6; NFR-SEC-020, NFR-SEC-032, NFR-REL-002).
"""

import os
import shutil
import subprocess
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
from datalab_launcher.templates import CreateRequest, build

ROOT = Path(__file__).resolve().parents[2]
SOCKET = Path("/var/run/docker.sock")
# One identifier per process, shared by the copies of this module that `load()` makes: the
# safeguard below removes only what carries it, never the objects of another run.
RUN = os.environ.setdefault("DL_SANDBOX_TEST_RUN", uuid.uuid4().hex[:8])


DOCKER = shutil.which("docker") or "docker"


def docker_cli(*arguments: str, check: bool = True) -> str:
    done = subprocess.run(  # noqa: S603 - fixed docker commands of the tests
        [DOCKER, *arguments], capture_output=True, text=True, check=check, timeout=300
    )
    return done.stdout.strip() + done.stderr.strip()


@pytest.fixture(scope="module")
def image() -> Iterator[str]:
    tag = f"datalab/sandbox-base:test-{RUN}"
    docker_cli("build", "-q", "-f", "images/sandbox-base/Dockerfile", "-t", tag, str(ROOT))
    yield docker_cli("image", "inspect", "--format", "{{.Id}}", tag).split("\n")[0]
    docker_cli("rmi", "-f", tag, check=False)


@pytest.fixture(scope="module")
def api_container(image: str) -> Iterator[str]:
    """A container standing for the API service: the launcher connects it to each sandbox's own
    network."""
    name = f"datalab-test-api-{RUN}"
    docker_cli(
        "run",
        "--detach",
        "--name",
        name,
        "--read-only",
        image,
        "python",
        "-m",
        "http.server",
        "8090",
    )
    yield name
    docker_cli("rm", "-f", name, check=False)


@pytest.fixture
def settings(image: str, api_container: str) -> LauncherSettings:
    return config.load(
        LauncherSettings,
        {
            "DL_LAUNCHER_RUNTIME": "development",
            "DL_LAUNCHER_ALLOW_DEVELOPMENT": "on",
            "DL_LAUNCHER_IMAGES": f"base={image}",
            "DL_LAUNCHER_INSTALLATION": f"test-{RUN}",
            "DL_LAUNCHER_API_CONTAINER": api_container,
        },
    )


def removed_by_label(label: str, api: str) -> None:
    """Remove the containers and the networks with this label. The API stand-in is connected to
    each network and keeps it until it is disconnected: a plain `network rm` leaves it (#226)."""
    names = docker_cli("ps", "-aq", "--filter", label).split()
    if names:
        docker_cli("rm", "-f", *names, check=False)
    for network in docker_cli("network", "ls", "-q", "--filter", label).split():
        docker_cli("network", "disconnect", "-f", network, api, check=False)
        docker_cli("network", "rm", network, check=False)


@pytest.fixture
def launcher(settings: LauncherSettings) -> Iterator[Launcher]:
    clock = ManualClock(START)
    yield Launcher(Docker(SOCKET), settings, clock)
    removed_by_label(f"label=datalab.installation={settings.installation}", settings.api_container)


def body(image: str, **changes: Any) -> CreateRequest:
    return CreateRequest.model_validate(
        {
            "kind": "task",
            "image": image,
            "workspace_id": "ws-1",
            "user_id": "user-1",
            "object_id": "task-1",
            **changes,
        }
    )


async def start(
    launcher: Launcher, settings: LauncherSettings, image: str, command: list[str], **resources: int
) -> str:
    """A sandbox of the launcher's template running `command` instead of the image's task. The
    test sets the command on the container's configuration; no request can."""
    sandbox_id = uuid.uuid4().hex
    name = f"datalab-sandbox-{sandbox_id}"
    expires = launcher.clock.now().timestamp()
    spec = build(body(image, resources=resources), sandbox_id, settings, expires)
    spec["Cmd"] = command
    labels = {"datalab.sandbox": sandbox_id, "datalab.installation": settings.installation}
    launcher.runtime.create_network(name, labels)
    launcher.runtime.create(name, spec)
    launcher.runtime.connect(name, settings.api_container, "sandbox-api")
    launcher.runtime.start(name)
    launcher.owned.add(sandbox_id)
    return sandbox_id


def wait_until_it_ends(launcher: Launcher, sandbox_id: str) -> None:
    for _ in range(300):
        found = launcher.runtime.get(f"datalab-sandbox-{sandbox_id}")
        if found is None or found.status == "exited":
            return
        time.sleep(0.1)


def logs(sandbox_id: str) -> str:
    return docker_cli("logs", f"datalab-sandbox-{sandbox_id}")


@pytest.mark.anyio
@pytest.mark.req("NFR-SEC-020")
@pytest.mark.req("NFR-SEC-032")
async def test_the_built_in_task_runs_in_a_labelled_hardened_container(
    launcher: Launcher, image: str, settings: LauncherSettings
) -> None:
    created = await launcher.create(body(image))
    sandbox = created.sandbox_id
    wait_until_it_ends(launcher, sandbox)
    assert logs(sandbox) == '{"result": "pong"}'
    name = f"datalab-sandbox-{sandbox}"
    inspected = docker_cli(
        "inspect",
        "--format",
        "{{.Config.User}} {{.HostConfig.ReadonlyRootfs}} {{.HostConfig.CapDrop}} "
        "{{.HostConfig.SecurityOpt}} {{.HostConfig.Privileged}} {{.HostConfig.NetworkMode}} "
        '{{index .Config.Labels "datalab.workspace"}} {{index .Config.Labels "datalab.kind"}}',
        name,
    )
    assert inspected == (f"10001:10001 true [ALL] [no-new-privileges:true] false {name} ws-1 task")
    # The network is internal and its own; the API service is on it (the finished task is not).
    network = docker_cli(
        "network",
        "inspect",
        "--format",
        "{{.Internal}} {{range .Containers}}{{.Name}}{{end}}",
        name,
    )
    assert network == f"true {settings.api_container}"
    state = await launcher.status(sandbox)
    assert state.state == "exited"
    assert state.cpu_seconds >= 0
    await launcher.stop(sandbox)
    assert launcher.runtime.get(name) is None
    assert docker_cli("network", "ls", "-q", "--filter", f"name={name}") == ""


@pytest.mark.anyio
@pytest.mark.req("NFR-SEC-020")
@pytest.mark.req("NFR-REL-002")
async def test_a_task_that_exhausts_memory_is_stopped_and_a_neighbour_is_not(
    launcher: Launcher, image: str, settings: LauncherSettings
) -> None:
    neighbour = await start(launcher, settings, image, SLEEP)
    hog = await start(
        launcher,
        settings,
        image,
        ["python", "-c", "x = bytearray(400 * 1024 * 1024)"],
        memory_mb=64,
    )
    wait_until_it_ends(launcher, hog)
    assert await launcher.reap() == [(hog, "resource_limit")]
    assert (await launcher.status(hog)).reason == "resource_limit"
    assert (await launcher.status(neighbour)).state == "running"


LISTEN = ["python", "-m", "http.server", "8090"]
SLEEP = ["python", "-c", "import time; time.sleep(120)"]
FORK = (
    "import os, time\n"
    "n = 0\n"
    "try:\n"
    "    while n < 200:\n"
    "        if os.fork() == 0:\n"
    "            time.sleep(3)\n"
    "            os._exit(0)\n"
    "        n += 1\n"
    "except OSError:\n"
    "    pass\n"
    "print(n)\n"
)


@pytest.mark.anyio
@pytest.mark.req("T-SBX-07")
@pytest.mark.req("NFR-REL-002")
async def test_a_fork_bomb_is_held_to_the_process_limit(
    launcher: Launcher, image: str, settings: LauncherSettings
) -> None:
    sandbox = await start(launcher, settings, image, ["python", "-c", FORK], pids=16)
    wait_until_it_ends(launcher, sandbox)
    assert 0 < int(logs(sandbox)) < 16


@pytest.mark.anyio
@pytest.mark.req("T-SBX-07")
async def test_a_task_cannot_fill_more_than_its_scratch_volume(
    launcher: Launcher, image: str, settings: LauncherSettings
) -> None:
    script = (
        "try:\n"
        "    open('/scratch/f', 'wb').write(bytes(64 * 1024 * 1024))\n"
        "    print('written')\n"
        "except OSError:\n"
        "    print('full')\n"
    )
    sandbox = await start(launcher, settings, image, ["python", "-c", script], scratch_mb=4)
    wait_until_it_ends(launcher, sandbox)
    assert logs(sandbox) == "full"


@pytest.mark.anyio
@pytest.mark.req("NFR-SEC-020")
async def test_a_task_past_its_time_limit_is_removed(
    launcher: Launcher, image: str, settings: LauncherSettings
) -> None:
    sandbox = await start(launcher, settings, image, SLEEP, seconds=5)
    assert await launcher.reap() == []
    launcher.clock.advance(6)  # type: ignore[attr-defined]
    assert await launcher.reap() == [(sandbox, "time_limit")]
    assert launcher.runtime.get(f"datalab-sandbox-{sandbox}") is None


@pytest.mark.anyio
@pytest.mark.req("NFR-SEC-020")
async def test_after_a_launcher_restart_sandboxes_without_an_owner_are_removed(
    launcher: Launcher, image: str, settings: LauncherSettings
) -> None:
    first = await start(launcher, settings, image, SLEEP)
    restarted = Launcher(Docker(SOCKET), settings, launcher.clock)
    assert await restarted.reap() == [(first, "orphaned")]
    assert launcher.runtime.get(f"datalab-sandbox-{first}") is None


REACH = (
    "import socket, sys\n"
    "def reach(host, port):\n"
    "    try:\n"
    "        socket.create_connection((host, port), timeout=3).close()\n"
    "        return True\n"
    "    except OSError:\n"
    "        return False\n"
    "print(*(reach(host, int(port)) for host, port in (a.split(':') for a in sys.argv[1:])))\n"
)


def address_on(container: str, network: str) -> str:
    return docker_cli(
        "inspect",
        "--format",
        f'{{{{(index .NetworkSettings.Networks "{network}").IPAddress}}}}',
        container,
    )


@pytest.fixture
def internal_service(image: str, api_container: str) -> Iterator[tuple[str, str]]:
    """A stand-in for an internal service (PostgreSQL, the query service) on a second internal
    network, which the API stand-in container is also on, as the API service is on `internal`.
    Yields the network's name and the service's container."""
    network, service = f"datalab-test-internal-{RUN}", f"datalab-test-service-{RUN}"
    docker_cli("network", "create", "--internal", network)
    docker_cli(
        "run", "--detach", "--name", service, "--network", network, "--read-only", image,
        "python", "-m", "http.server", "8090",
    )  # fmt: skip
    docker_cli("network", "connect", network, api_container)
    yield network, service
    docker_cli("rm", "-f", service, check=False)
    docker_cli("network", "disconnect", "-f", network, api_container, check=False)
    docker_cli("network", "rm", network, check=False)


def reachable_from(container: str, *targets: str) -> list[str]:
    """For each `host:port`, whether `container` connects to it."""
    return docker_cli("exec", container, "python", "-c", REACH, *targets).split()


@pytest.mark.anyio
@pytest.mark.req("NFR-SEC-020")
@pytest.mark.req("T-SBX-02")
@pytest.mark.req("T-SBX-12")
async def test_a_sandbox_reaches_the_listener_and_neither_another_sandbox_nor_anything_else(
    launcher: Launcher,
    image: str,
    settings: LauncherSettings,
    api_container: str,
    internal_service: tuple[str, str],
) -> None:
    network, service = internal_service
    # A neighbour sandbox that listens, with the API service connected to its network as to every
    # sandbox's.
    neighbour = await start(launcher, settings, image, LISTEN)
    neighbour_name = f"datalab-sandbox-{neighbour}"
    targets = {
        "neighbour": f"{address_on(neighbour_name, neighbour_name)}:8090",
        "internal service": f"{address_on(service, network)}:8090",
        # The API container's address on the internal network: its own ports, not the listener's.
        "api on the internal network": f"{address_on(api_container, network)}:8090",
    }
    # The controls: each target is live, reached from the API stand-in, which is on every one of
    # these networks. Without them a refusal below could be an absent server.
    for _ in range(50):
        if reachable_from(api_container, *targets.values()) == ["True"] * 3:
            break
        time.sleep(0.2)
    assert reachable_from(api_container, *targets.values()) == ["True"] * 3
    probe = await start(
        launcher, settings, image, ["python", "-c", REACH, "sandbox-api:8090", *targets.values()]
    )
    wait_until_it_ends(launcher, probe)
    # The listener of the API service answers (the same port the API stand-in serves); none of the
    # live targets does, from the sandbox's own network.
    assert logs(probe) == "True False False False"
    outside = await start(
        launcher, settings, image, ["python", "-c", REACH, "8.8.8.8:53", "sandbox-api:8090"]
    )
    wait_until_it_ends(launcher, outside)
    assert logs(outside) == "False True"


# The safeguard of #226: the engine has a few dozen address ranges, and a network left behind by a
# test makes the launcher's next `create_network` answer 400. At the end of the session no
# container and no network of a sandbox test installation may remain: a leak fails the session
# visibly and is removed, so that it does not poison the next run.
# The installations of this run: `test-<run>` (launcher containers), `escape-<run>` (the escape
# suite) and `<compose project>-escape-<run>` (the escape suite on the installed stack).
THIS_RUN = (f"test-{RUN}", f"escape-{RUN}")
THIS_RUN_END = f"-escape-{RUN}"


def engine_output(*arguments: str) -> str:
    done = subprocess.run(  # noqa: S603 - fixed docker commands of the tests
        [DOCKER, *arguments], capture_output=True, text=True, check=False, timeout=120
    )
    return done.stdout.strip()


def _labelled(name_field: str, *listing: str) -> dict[str, tuple[str, str]]:
    """Identifier to (name, installation) of the objects that this run's installations own."""
    found: dict[str, tuple[str, str]] = {}
    for line in engine_output(
        *listing,
        "--format",
        f'{{{{.ID}}}} {{{{.{name_field}}}}} {{{{.Label "datalab.installation"}}}}',
    ).splitlines():
        identifier, name, installation = line.split(" ", 2)
        if installation in THIS_RUN or installation.endswith(THIS_RUN_END):
            found[identifier] = (name, installation)
    return found


@pytest.fixture(scope="session", autouse=True)
def no_sandbox_object_is_left_behind() -> Iterator[None]:
    yield
    if shutil.which("docker") is None or not engine_output("info", "--format", "{{.ID}}"):
        return  # no engine: no sandbox test ran
    filtered = ("--filter", "label=datalab.installation")
    containers = _labelled("Names", "ps", "-a", *filtered)
    networks = _labelled("Name", "network", "ls", *filtered)
    if containers:
        engine_output("rm", "-f", *containers)
    for network in networks:
        # A container still attached (the API stand-in) would keep the network.
        attached = engine_output(
            "network", "inspect", "--format", "{{range .Containers}}{{.Name}} {{end}}", network
        )
        for name in attached.split():
            engine_output("network", "disconnect", "-f", network, name)
        engine_output("network", "rm", network)
    # `engine_output` hides a failed removal: look again.
    still = _labelled("Names", "ps", "-a", *filtered) | _labelled(
        "Name", "network", "ls", *filtered
    )
    leaked = containers | networks
    assert not leaked, (
        "#226 safeguard: the sandbox tests left objects behind "
        f"(name, installation): {sorted(leaked.values())}; "
        f"still present after removal: {sorted(still.values())}"
    )
