# SPDX-License-Identifier: AGPL-3.0-or-later
"""Real parser sandboxes started by the launcher on the local container engine, in development mode
(runc) as #185 decision 5 says: each format is parsed in the sandbox, the file is read-only,
nothing else of the storage is visible, there is no network, and what the parser's own checks do
not stop the sandbox's limits do (WP-M2-03, acceptance criteria 3 and 4; NFR-SEC-009,
T-SBX-07).

The storage volume is a volume of the local driver bound to a folder of the test, so that the test
can prepare the upload's folders and read what the parser wrote, as the API service does on the
installed stack. The folders are opened to the sandbox's user the way its owner would.
"""

import io
import json
import os
import shutil
import subprocess
import time
import uuid
import zipfile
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
from datalab_launcher.templates import CreateRequest, build

ROOT = Path(__file__).resolve().parents[2]
SOCKET = Path("/var/run/docker.sock")
RUN = os.environ.setdefault("DL_SANDBOX_TEST_RUN", uuid.uuid4().hex[:8])
DOCKER = shutil.which("docker") or "docker"
WORKSPACE = "01900000-0000-7000-8000-000000000001"


def docker_cli(*arguments: str, check: bool = True) -> str:
    done = subprocess.run(  # noqa: S603 - fixed docker commands of the tests
        [DOCKER, *arguments], capture_output=True, text=True, check=check, timeout=600
    )
    return done.stdout.strip() + done.stderr.strip()


@pytest.fixture(scope="module")
def image() -> Iterator[str]:
    tag = f"datalab/sandbox-parser:test-{RUN}"
    docker_cli("build", "-q", "-f", "images/sandbox-parser/Dockerfile", "-t", tag, str(ROOT))
    yield docker_cli("image", "inspect", "--format", "{{.Id}}", tag).split("\n")[0]
    docker_cli("rmi", "-f", tag, check=False)


@pytest.fixture(scope="module")
def storage(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    """The storage volume: a local volume bound to a folder the test owns."""
    folder = tmp_path_factory.mktemp("storage")
    folder.chmod(0o755)
    volume = f"datalab-test-storage-{RUN}"
    docker_cli(
        "volume",
        "create",
        "--driver",
        "local",
        "--opt",
        "type=none",
        "--opt",
        "o=bind",
        "--opt",
        f"device={folder}",
        volume,
    )
    yield folder
    docker_cli("volume", "rm", "-f", volume, check=False)


@pytest.fixture
def launcher(image: str, storage: Path) -> Iterator[Launcher]:
    settings = config.load(
        LauncherSettings,
        {
            "DL_LAUNCHER_RUNTIME": "development",
            "DL_LAUNCHER_ALLOW_DEVELOPMENT": "on",
            "DL_LAUNCHER_IMAGES": f"parser={image}",
            "DL_LAUNCHER_INSTALLATION": f"test-{RUN}",
            "DL_LAUNCHER_STORAGE_VOLUME": f"datalab-test-storage-{RUN}",
        },
    )
    found = Launcher(Docker(SOCKET), settings, ManualClock(START))
    yield found
    for name in docker_cli(
        "ps", "-aq", "--filter", f"label=datalab.installation={settings.installation}"
    ).split():
        docker_cli("rm", "-f", name, check=False)


def prepare(storage: Path, upload: str, sandbox: str, content: bytes) -> tuple[Path, Path]:
    """The folders of one parse, as the API service prepares them: the raw file in one, an empty
    folder for the results in the other, both open to the sandbox's user."""
    base = storage / "uploads" / WORKSPACE / upload
    inputs, outputs = base / f"in-{sandbox}", base / f"out-{sandbox}"
    for folder in (storage / "uploads", storage / "uploads" / WORKSPACE, base):
        folder.mkdir(exist_ok=True)
        folder.chmod(0o755)
    inputs.mkdir()
    inputs.chmod(0o755)
    outputs.mkdir()
    outputs.chmod(0o777)
    (inputs / "original").write_bytes(content)
    (inputs / "original").chmod(0o644)
    return inputs, outputs


def request(
    launcher: Launcher, upload: str, sandbox: str, job: dict[str, Any], **limits: int
) -> CreateRequest:
    return CreateRequest.model_validate(
        {
            "kind": "parser",
            "image": dict(launcher.settings.images)["parser"],
            "workspace_id": WORKSPACE,
            "user_id": "01900000-0000-7000-8000-0000000000aa",
            "object_id": upload,
            "sandbox_id": sandbox,
            "job": json.dumps(job),
            "resources": limits,
        }
    )


async def parse(
    launcher: Launcher,
    storage: Path,
    content: bytes,
    job: dict[str, Any] | None = None,
    **limits: int,
) -> tuple[Any, Path]:
    upload, sandbox = str(uuid.uuid4()), uuid.uuid4().hex
    _, outputs = prepare(storage, upload, sandbox, content)
    await launcher.create(
        request(launcher, upload, sandbox, {"mode": "parse", **(job or {})}, **limits)
    )
    wait_until_it_ends(launcher, sandbox)
    return await launcher.status(sandbox), outputs


def wait_until_it_ends(launcher: Launcher, sandbox: str) -> None:
    for _ in range(600):
        found = launcher.runtime.get(f"datalab-sandbox-{sandbox}")
        if found is None or found.status == "exited":
            return
        time.sleep(0.1)


def report_of(outputs: Path) -> dict[str, Any]:
    found: dict[str, Any] = json.loads((outputs / "report.json").read_text(encoding="utf-8"))
    return found


def xlsx() -> bytes:
    import openpyxl  # type: ignore[import-untyped]  # openpyxl ships no type stubs

    book = openpyxl.Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.append(["k", "v"])
    sheet.append(["a", 1])
    sink = io.BytesIO()
    book.save(sink)
    return sink.getvalue()


def parquet() -> bytes:
    sink = io.BytesIO()
    pq.write_table(pa.table({"k": ["a"], "v": [1]}), sink)
    return sink.getvalue()


@pytest.mark.anyio
@pytest.mark.req("NFR-SEC-009")
@pytest.mark.req("FR-PREP-001")
@pytest.mark.parametrize(
    ("content", "expected"),
    [
        (b"k;v\na;1\n", "csv"),
        (xlsx(), "excel"),
        ((ROOT / "tests/fixtures/parser/sales.xls").read_bytes(), "excel"),
        (parquet(), "parquet"),
        (b'{"k": "a", "v": 1}\n', "json"),
    ],
)
async def test_each_format_is_parsed_in_a_real_sandbox_to_parquet(
    launcher: Launcher, storage: Path, content: bytes, expected: str
) -> None:
    state, outputs = await parse(launcher, storage, content)
    assert state.exit_code == 0
    report = report_of(outputs)
    assert report["ok"], report
    assert report["detected"]["format"] == expected
    assert (outputs / "parsed.parquet").stat().st_size == report["bytes"]
    table = pq.read_table(outputs / "parsed.parquet")
    if content[:4] == b"\xd0\xcf\x11\xe0":  # the old binary format
        assert table.column("produit").to_pylist() == ["stylo", "cahier"]
    else:
        assert table.to_pylist() == [{"k": "a", "v": 1}]


@pytest.mark.anyio
@pytest.mark.req("NFR-SEC-009")
async def test_the_sandbox_has_no_network_and_the_job_reaches_it_as_overrides(
    launcher: Launcher, storage: Path
) -> None:
    state, outputs = await parse(
        launcher, storage, b"a;b\n1;2\n", {"delimiter": ";", "column_types": {"a": "text"}}
    )
    assert state.exit_code == 0
    report = report_of(outputs)
    assert report["columns"] == [{"name": "a", "type": "text"}, {"name": "b", "type": "integer"}]
    name = f"datalab-sandbox-{state.sandbox_id}"
    inspected = docker_cli(
        "inspect",
        "--format",
        "{{.HostConfig.NetworkMode}} {{.HostConfig.ReadonlyRootfs}} {{.Config.User}} "
        "{{.HostConfig.CapDrop}} {{.HostConfig.Privileged}}",
        name,
    )
    assert inspected == "none true 10001:10001 [ALL] false"
    mounts = docker_cli(
        "inspect",
        "--format",
        "{{range .Mounts}}{{.Destination}}:{{.RW}} {{end}}",
        name,
    ).split()
    assert sorted(mounts) == ["/input:false", "/output:true"]


PROBE = r"""
import json, os, socket
found = {}
def attempt(name, action):
    try:
        action()
        found[name] = True
    except Exception:
        found[name] = False
def connect():
    s = socket.socket(); s.settimeout(2); s.connect(("1.1.1.1", 53))
attempt("connect", connect)
attempt("write_input", lambda: open("/input/original", "ab").write(b"x"))
attempt("create_in_input", lambda: open("/input/new", "w").write("x"))
attempt("delete_input", lambda: os.remove("/input/original"))
attempt("write_root", lambda: open("/etc/x", "w").write("x"))
attempt("climb", lambda: os.listdir("/input/../../.."))
found["input_entries"] = sorted(os.listdir("/input"))
found["output_entries"] = sorted(os.listdir("/output"))
found["root_entries"] = sorted(e for e in os.listdir("/") if e in ("uploads", "storage", "data"))
attempt("write_output", lambda: open("/output/ok", "w").write("x"))
print(json.dumps(found))
"""


@pytest.mark.anyio
@pytest.mark.req("NFR-SEC-009")
async def test_the_sandbox_reads_only_its_file_writes_only_its_output_and_reaches_nothing(
    launcher: Launcher, storage: Path
) -> None:
    other = await parse(launcher, storage, b"secret,other\n1,2\n")  # another upload, same volume
    upload, sandbox = str(uuid.uuid4()), uuid.uuid4().hex
    prepare(storage, upload, sandbox, b"a,b\n1,2\n")
    settings = launcher.settings
    spec = build(request(launcher, upload, sandbox, {"mode": "parse"}), sandbox, settings, 1000.0)
    spec["Cmd"] = ["python", "-I", "-c", PROBE]
    name = f"datalab-sandbox-{sandbox}"
    launcher.runtime.create(name, spec)
    launcher.runtime.start(name)
    launcher.owned.add(sandbox)
    wait_until_it_ends(launcher, sandbox)
    found = json.loads(docker_cli("logs", name))
    assert other[1].is_dir()
    assert found["connect"] is False
    assert found["write_input"] is False
    assert found["create_in_input"] is False
    assert found["delete_input"] is False
    assert found["write_root"] is False
    assert found["write_output"] is True
    # Only the raw file, under its name; no sibling upload, no storage folder, no other part.
    assert found["input_entries"] == ["original"]
    assert found["output_entries"] == []
    assert found["root_entries"] == []
    assert (
        storage / "uploads" / WORKSPACE / upload / f"in-{sandbox}" / "original"
    ).read_bytes() == (b"a,b\n1,2\n")


@pytest.mark.anyio
@pytest.mark.req("NFR-SEC-009")
async def test_a_zip_bomb_is_stopped_in_the_sandbox_with_a_named_error(
    launcher: Launcher, storage: Path
) -> None:
    sink = io.BytesIO()
    with zipfile.ZipFile(sink, "w", zipfile.ZIP_DEFLATED) as bomb:
        bomb.writestr("xl/workbook.xml", b"<workbook/>")
        bomb.writestr("xl/worksheets/sheet1.xml", b"0" * (400 * 1024 * 1024))
    state, outputs = await parse(launcher, storage, sink.getvalue())
    assert state.exit_code == 0
    report = report_of(outputs)
    assert not report["ok"]
    assert report["error"]["code"] == "archive_too_large"
    assert not (outputs / "parsed.parquet").exists()


@pytest.mark.anyio
@pytest.mark.req("NFR-SEC-009")
@pytest.mark.req("T-SBX-07")
async def test_a_parse_that_needs_more_memory_than_allowed_is_killed_by_the_sandbox(
    launcher: Launcher, storage: Path
) -> None:
    # A JSON record of 300 MiB in a sandbox of 64 MiB: the parser cannot even read it.
    record = b'{"a": "' + b"x" * (300 * 1024 * 1024) + b'"}\n'
    state, outputs = await parse(launcher, storage, record, memory_mb=64)
    assert (state.oom_killed, state.exit_code) != (False, 0)
    assert not (outputs / "report.json").exists()
    assert await launcher.reap() == [(state.sandbox_id, "resource_limit")]


@pytest.mark.anyio
@pytest.mark.req("NFR-SEC-009")
@pytest.mark.req("T-SBX-07")
async def test_a_parse_that_runs_past_its_time_is_removed_with_the_time_limit_reason(
    launcher: Launcher, storage: Path
) -> None:
    rows = b"".join(b"%d,%d,text-%d\n" % (i, i * 2, i) for i in range(3_000_000))
    upload, sandbox = str(uuid.uuid4()), uuid.uuid4().hex
    _, outputs = prepare(storage, upload, sandbox, b"a,b,c\n" + rows)
    await launcher.create(request(launcher, upload, sandbox, {"mode": "parse"}, seconds=1))
    time.sleep(1)
    assert isinstance(launcher.clock, ManualClock)
    launcher.clock.advance(5)
    assert await launcher.reap() == [(sandbox, "time_limit")]
    assert launcher.runtime.get(f"datalab-sandbox-{sandbox}") is None
    assert not (outputs / "report.json").exists()
