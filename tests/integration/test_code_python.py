# SPDX-License-Identifier: AGPL-3.0-or-later
"""A Python step of a recipe, from the cut of the plan to the plan that goes on (WP-M2-09,
acceptance criterion 5; FR-PREP-047, NFR-SEC-009): the query service writes the input, a code
sandbox (the launcher is a stand-in that runs the real step runner as a process) returns a
dataframe, the file is checked as data, a failure is reported on the step, the sandbox and its
folders are always removed, and the audit log records the sandbox. Parquet is read through the
query service only."""

import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pyarrow as pa  # type: ignore[import-untyped]  # pyarrow ships no type stubs
import pytest
from datalab_api.prepare import service as prepare
from datalab_api.sandbox_api import service as sandbox_api
from datalab_common import layout
from datalab_common.errors import ValidationFailedError
from datalab_common.query_context import QueryContext
from datalab_common.storage import LocalStorage
from datalab_query.executor import ExecutorConfig, QueryService
from datalab_query.extracts import writer
from datalab_query.guard import Relation
from datalab_query.planner.materialise import run_cuts, write_plan
from datalab_query.planner.plan import ExtractSource, PlanNode, QueryRequest, Scan
from datalab_query.planner.recipe import compose
from datalab_query.planner.steptypes import load

from .conftest import ApiSite
from .fake_launcher import FakeLauncher
from .test_catalogue_objects import events

pytestmark = pytest.mark.anyio
RECIPE = uuid.UUID("01900000-0000-7000-8000-0000000000aa")
STEPS = Path(__file__).resolve().parents[2] / "steps"


@pytest.fixture
def launcher_client(tmp_path: Path) -> FakeLauncher:
    return FakeLauncher(tmp_path / "storage")


@pytest.fixture
def query(tmp_path: Path) -> Iterator[QueryService]:
    config = ExecutorConfig(
        storage_root=tmp_path / "storage", spill_path=tmp_path / "spill", workers=1, threads=1,
        memory_mb=400, spill_mb=2048, per_user_limit=2, time_budget_seconds=60.0,
        batch_rows=1000, cancel_grace_seconds=0.5,
    )  # fmt: skip
    with QueryService(config) as running:
        yield running


def source_in(root: Path) -> ExtractSource:
    dataset = uuid.uuid4()
    key = layout.extract_part(dataset, 1, 0)
    folder = root / layout.extract_version(dataset, 1)
    folder.mkdir(parents=True)
    table = pa.table({"id": list(range(10)), "grp": [i % 2 for i in range(10)]})
    writer.write_batches(folder, table.schema, table.to_batches(), first=0)
    return ExtractSource(dataset_id=dataset, version=1, files=(key,))


def recipe_plan(source: ExtractSource, code: str) -> tuple[PlanNode, dict[str, Any]]:
    registry = load(STEPS)
    steps = [
        {"id": "s_aaaaaa", "type": "code.python", "type_version": 1, "params": {}, "code": code}
    ]
    composed = compose(registry, steps, {"orders": Relation(Scan(source=source), ("id", "grp"))})
    return composed.plan, composed.python_jobs


async def step(
    api_site: ApiSite, launcher: FakeLauncher, tmp_path: Path
) -> prepare.SandboxedPython:
    if "ada" not in api_site.users:
        await api_site.person("ada")
    app: Any = api_site.transport.app
    return prepare.SandboxedPython(
        api_site.database,
        LocalStorage(tmp_path / "storage"),
        sandbox_api.CodeSandbox(app.state.sandboxes),
        user_id=api_site.users["ada"],
        workspace_id=uuid.UUID(int=5),
        recipe_id=RECIPE,
    )


def left_behind(tmp_path: Path) -> list[str]:
    base = tmp_path / "storage" / "code"
    return sorted(str(p) for p in base.glob("*/*/*")) if base.exists() else []


@pytest.mark.req("FR-PREP-047")
async def test_the_plan_goes_on_from_the_dataframe_the_sandbox_returned(
    api_site: ApiSite, launcher_client: FakeLauncher, query: QueryService, tmp_path: Path
) -> None:
    runner = await step(api_site, launcher_client, tmp_path)
    plan, jobs = recipe_plan(
        source_in(tmp_path / "storage"), "df['n'] = df['id'] * 10\nreturn df[df['grp'] == 1]"
    )
    cut = await run_cuts(
        plan, jobs, write=write_plan(tmp_path / "storage"), runner=runner, root=tmp_path / "storage"
    )
    try:
        context = QueryContext(user_id=api_site.users["ada"], workspace_id=uuid.UUID(int=5))
        table = query.submit(
            QueryRequest(query_id=uuid.uuid4(), context=context, plan=cut.plan)
        ).table()
    finally:
        cut.discard()
    assert sorted(table["n"].to_pylist()) == [10, 30, 50, 70, 90]
    assert launcher_client.created[0]["kind"] == "code"
    assert launcher_client.created[0]["token"] is None
    assert launcher_client.inputs_seen == [["code.py", "input.parquet", "params.json"]]
    assert left_behind(tmp_path) == []
    started = await events(api_site, "sandbox.started")
    stopped = await events(api_site, "sandbox.stopped")
    assert [e.details["kind"] for e in started] == ["code"]
    assert [e.details["kind"] for e in stopped] == ["code"]


async def failing(
    api_site: ApiSite, launcher: FakeLauncher, tmp_path: Path, code: str
) -> ValidationFailedError:
    runner = await step(api_site, launcher, tmp_path)
    plan, jobs = recipe_plan(source_in(tmp_path / "storage"), code)
    with pytest.raises(ValidationFailedError) as raised:
        await run_cuts(
            plan, jobs, write=write_plan(tmp_path / "storage"), runner=runner,
            root=tmp_path / "storage",
        )  # fmt: skip
    assert left_behind(tmp_path) == []
    return raised.value


@pytest.mark.req("FR-PREP-047")
async def test_a_failure_of_the_code_is_reported_on_the_step_and_its_line(
    api_site: ApiSite, launcher_client: FakeLauncher, tmp_path: Path
) -> None:
    error = await failing(api_site, launcher_client, tmp_path, "x = 1\nraise ValueError('v')")
    [problem] = error.problems
    assert (problem.path, problem.code) == ("/steps/0/code", "python_failed")
    assert problem.position is not None


@pytest.mark.req("FR-PREP-047")
@pytest.mark.parametrize(
    ("setting", "code"),
    [("resource_limit", "python_limit"), ("time_limit", "python_limit")],
)
async def test_a_limit_reached_is_reported_on_the_step(
    api_site: ApiSite, launcher_client: FakeLauncher, tmp_path: Path, setting: str, code: str
) -> None:
    launcher_client.limit = setting
    error = await failing(api_site, launcher_client, tmp_path, "return df")
    assert [(p.path, p.code) for p in error.problems] == [("/steps/0/code", code)]


@pytest.mark.req("FR-PREP-047")
async def test_a_crashed_or_unreachable_sandbox_is_reported_on_the_step(
    api_site: ApiSite, launcher_client: FakeLauncher, tmp_path: Path
) -> None:
    launcher_client.crash = True
    error = await failing(api_site, launcher_client, tmp_path, "return df")
    assert error.problems[0].code == "python_failed"
    launcher_client.crash = False
    launcher_client.down = True
    error = await failing(api_site, launcher_client, tmp_path, "return df")
    assert error.problems[0].code == "python_unavailable"


@pytest.mark.req("FR-PREP-047")
@pytest.mark.req("NFR-SEC-009")
@pytest.mark.parametrize("kind", ["symlink", "garbage", "no report", "huge report"])
async def test_what_the_sandbox_writes_is_data_never_followed_or_trusted(
    api_site: ApiSite, launcher_client: FakeLauncher, tmp_path: Path, kind: str
) -> None:
    def tamper(output: Path) -> None:
        if kind == "symlink":
            (output / "report.json").write_text('{"ok": true}')
            (output / "result.parquet").symlink_to("/etc/passwd")
        elif kind == "garbage":
            (output / "report.json").write_text('{"ok": true}')
            (output / "result.parquet").write_bytes(b"not parquet")
        elif kind == "huge report":
            (output / "report.json").write_text(" " * 100_000)

    launcher_client.tamper = tamper
    error = await failing(api_site, launcher_client, tmp_path, "return df")
    expected = {"symlink": "python_invalid_result", "garbage": "python_invalid_result"}
    assert error.problems[0].code == expected.get(kind, "python_failed")
