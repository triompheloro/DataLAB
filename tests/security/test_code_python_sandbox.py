# SPDX-License-Identifier: AGPL-3.0-or-later
"""Real Python step sandboxes started by the launcher on the local container engine, in
development mode (runc) as #185 decision 5 says (WP-M2-09, acceptance criterion 5; FR-PREP-047,
NFR-SEC-007, NFR-SEC-020, T-SBX-02, T-SBX-04, T-SBX-07).

The step runs in the base image: the input is read-only, nothing else of the storage is visible,
there is no network and so no call to the listener, and what the code returns is a file that the
caller reads as data. The storage volume is a local volume bound to a folder of the test, as in
test_parser_sandbox.py."""

import json
import os
import shutil
import subprocess
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pyarrow as pa  # type: ignore[import-untyped]  # pyarrow ships no type stubs
import pyarrow.parquet as pq  # type: ignore[import-untyped]  # pyarrow ships no type stubs
import pytest
from datalab_common import config
from datalab_common.clock import ManualClock
from datalab_common.testing import START
from datalab_launcher.runtime import Docker
from datalab_launcher.service import Launcher
from datalab_launcher.settings import LauncherSettings
from datalab_launcher.templates import CreateRequest

ROOT = Path(__file__).resolve().parents[2]
SOCKET = Path("/var/run/docker.sock")
RUN = os.environ.setdefault("DL_SANDBOX_TEST_RUN", uuid.uuid4().hex[:8])
DOCKER = shutil.which("docker") or "docker"
WORKSPACE = "01900000-0000-7000-8000-000000000001"
RECIPE = "01900000-0000-7000-8000-000000000009"


def docker_cli(*arguments: str, check: bool = True) -> str:
    done = subprocess.run(  # noqa: S603 - fixed docker commands of the tests
        [DOCKER, *arguments], capture_output=True, text=True, check=check, timeout=900
    )
    return done.stdout.strip() + done.stderr.strip()


@pytest.fixture(scope="module")
def image() -> Iterator[str]:
    tag = f"datalab/sandbox-base:test-{RUN}"
    docker_cli("build", "-q", "-f", "images/sandbox-base/Dockerfile", "-t", tag, str(ROOT))
    yield docker_cli("image", "inspect", "--format", "{{.Id}}", tag).split("\n")[0]
    docker_cli("rmi", "-f", tag, check=False)


@pytest.fixture(scope="module")
def storage(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    folder = tmp_path_factory.mktemp("storage")
    folder.chmod(0o755)
    volume = f"datalab-test-code-storage-{RUN}"
    docker_cli(
        "volume", "create", "--driver", "local", "--opt", "type=none", "--opt", "o=bind",
        "--opt", f"device={folder}", volume,
    )  # fmt: skip
    yield folder
    docker_cli("volume", "rm", "-f", volume, check=False)


@pytest.fixture
def launcher(image: str, storage: Path) -> Iterator[Launcher]:
    settings = config.load(
        LauncherSettings,
        {
            "DL_LAUNCHER_RUNTIME": "development",
            "DL_LAUNCHER_ALLOW_DEVELOPMENT": "on",
            "DL_LAUNCHER_IMAGES": f"base={image}",
            "DL_LAUNCHER_INSTALLATION": f"test-code-{RUN}",
            "DL_LAUNCHER_STORAGE_VOLUME": f"datalab-test-code-storage-{RUN}",
        },
    )
    found = Launcher(Docker(SOCKET), settings, ManualClock(START))
    yield found
    for name in docker_cli(
        "ps", "-aq", "--filter", f"label=datalab.installation={settings.installation}"
    ).split():
        docker_cli("rm", "-f", name, check=False)


def prepare(
    storage: Path, sandbox: str, code: str, table: pa.Table | None = None
) -> tuple[Path, Path]:
    """The two folders of one run, as the API service prepares them, open to the sandbox's user."""
    base = storage / "code" / WORKSPACE / RECIPE
    inputs, outputs = base / f"in-{sandbox}", base / f"out-{sandbox}"
    for folder in (storage / "code", storage / "code" / WORKSPACE, base):
        folder.mkdir(exist_ok=True)
        folder.chmod(0o755)
    inputs.mkdir()
    inputs.chmod(0o755)
    outputs.mkdir()
    outputs.chmod(0o777)
    pq.write_table(
        table or pa.table({"id": [1, 2, 3], "name": ["a", "b", "c"]}), inputs / "input.parquet"
    )
    (inputs / "code.py").write_text(code, encoding="utf-8")
    (inputs / "params.json").write_text(json.dumps({"factor": 3}), encoding="utf-8")
    for name in ("input.parquet", "code.py", "params.json"):
        (inputs / name).chmod(0o644)
    return inputs, outputs


async def run_step(
    launcher: Launcher,
    image: str,
    storage: Path,
    code: str,
    *,
    seconds: int = 120,
    memory_mb: int = 512,
) -> tuple[Any, Path]:
    sandbox = uuid.uuid4().hex
    _, outputs = prepare(storage, sandbox, code)
    request = CreateRequest.model_validate(
        {
            "kind": "code",
            "image": image,
            "workspace_id": WORKSPACE,
            "user_id": "ada",
            "object_id": RECIPE,
            "sandbox_id": sandbox,
            "resources": {"seconds": seconds, "memory_mb": memory_mb},
        }
    )
    await launcher.create(request)
    deadline = time.monotonic() + seconds + 30
    while True:
        found = await launcher.status(sandbox)
        if found.state == "exited" or time.monotonic() > deadline:
            break
        time.sleep(0.3)
    ended = await launcher.stop(sandbox)
    return (found, ended), outputs


def report_of(outputs: Path) -> dict[str, Any]:
    return dict(json.loads((outputs / "report.json").read_text(encoding="utf-8")))


@pytest.mark.req("FR-PREP-047")
@pytest.mark.anyio
async def test_a_python_step_runs_in_a_sandbox_and_returns_a_dataframe(
    launcher: Launcher, image: str, storage: Path
) -> None:
    (found, _), outputs = await run_step(
        launcher, image, storage, "df['tripled'] = df['id'] * params['factor']\nreturn df"
    )
    assert found.exit_code == 0
    assert report_of(outputs) == {"ok": True}
    table = pq.read_table(outputs / "result.parquet")
    assert table["tripled"].to_pylist() == [3, 6, 9]


@pytest.mark.req("FR-PREP-047")
@pytest.mark.anyio
async def test_a_failure_of_the_code_is_reported_on_its_line_and_the_sandbox_is_removed(
    launcher: Launcher, image: str, storage: Path
) -> None:
    (_, ended), outputs = await run_step(
        launcher, image, storage, "x = 1\nraise RuntimeError('no')"
    )
    assert report_of(outputs) == {"ok": False, "code": "python_failed", "line": 2}
    assert not (outputs / "result.parquet").exists()
    assert ended.state == "stopped"
    assert docker_cli("ps", "-aq", "--filter", f"label=datalab.installation=test-code-{RUN}") == ""


PROBE = """
import json, os, socket
found = {}
for name, target in (("listener", ("sandbox-api", 8443)), ("internet", ("93.184.216.34", 80)),
                     ("loopback", ("127.0.0.1", 9)), ("dns", ("example.com", 80))):
    try:
        socket.create_connection(target, timeout=3).close()
        found[name] = "reached"
    except OSError:
        found[name] = "unreachable"
found["env"] = sorted(k for k in os.environ if "TOKEN" in k or k.endswith("_URL"))
found["input_writable"] = os.access("/input", os.W_OK)
try:
    open("/input/new.txt", "w").close()
    found["input_write"] = "written"
except OSError:
    found["input_write"] = "refused"
found["storage"] = sorted(os.listdir("/"))
found["output_listing"] = sorted(os.listdir("/output"))
try:
    found["root_write"] = "written" if open("/etc/x", "w") else ""
except OSError:
    found["root_write"] = "refused"
found["uid"] = os.getuid()
with open("/output/probe.json", "w") as handle:
    json.dump(found, handle)
return df
"""


@pytest.mark.req("FR-PREP-047")
@pytest.mark.req("T-SBX-02")
@pytest.mark.req("T-SBX-04")
@pytest.mark.anyio
async def test_the_code_reaches_nothing_not_even_the_listener_and_cannot_write_its_input(
    launcher: Launcher, image: str, storage: Path
) -> None:
    (found, _), outputs = await run_step(launcher, image, storage, PROBE)
    assert found.exit_code == 0
    seen = json.loads((outputs / "probe.json").read_text(encoding="utf-8"))
    assert seen["listener"] == seen["internet"] == seen["loopback"] == seen["dns"] == "unreachable"
    assert seen["env"] == []  # no token and no listener address were given
    assert seen["input_write"] == "refused"
    assert seen["root_write"] == "refused"
    assert seen["uid"] == 10001
    assert "code" not in seen["storage"]  # the rest of the storage volume is not there


@pytest.mark.req("FR-PREP-047")
@pytest.mark.req("T-SBX-07")
@pytest.mark.anyio
async def test_code_that_runs_out_of_time_or_memory_is_stopped_and_reported_by_the_launcher(
    launcher: Launcher, image: str, storage: Path
) -> None:
    (found, ended), _ = await run_step(
        launcher, image, storage, "x = ['x' * 10**6 for _ in range(4000)]\nreturn df", memory_mb=128
    )
    assert found.oom_killed or found.exit_code not in (0, None) or ended.reason == "resource_limit"
