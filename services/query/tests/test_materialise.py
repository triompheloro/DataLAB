# SPDX-License-Identifier: AGPL-3.0-or-later
# ruff: noqa: S608 - the SQL that reads the fixture is fixed text
"""The cut of a plan at a Python step (WP-M2-09, acceptance criterion 5; sandbox.md, "Data access
from a sandbox"): the secured result of the steps before is written as Parquet, a sandbox returns
a file, the file is checked as data, and the plan goes on from it."""

import datetime
import decimal
import os
import uuid
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa  # type: ignore[import-untyped]  # pyarrow ships no type stubs
import pyarrow.compute as pc  # type: ignore[import-untyped]  # pyarrow ships no type stubs
import pyarrow.parquet as pq  # type: ignore[import-untyped]  # pyarrow ships no type stubs
import pytest
from datalab_common.errors import ValidationFailedError
from datalab_query.guard import Relation
from datalab_query.guard.connection import locked_connection
from datalab_query.planner.materialise import (
    CodeStepError,
    Limits,
    check_returned,
    run_cuts,
    write_plan,
)
from datalab_query.planner.plan import (
    ExtractSource,
    Limit,
    Materialise,
    PlanNode,
    Scan,
    parse_plan,
)
from datalab_query.planner.recipe import PythonJob, compose
from datalab_query.sqlgen.relation import build

from .helpers import make_extract
from .steptypes_kit import registry_with_fixtures

COLUMNS = ("id", "grp", "value", "label")


@pytest.fixture
def extract(tmp_path: Path) -> tuple[ExtractSource, Path]:
    return make_extract(tmp_path, 20)[0], tmp_path


def rows(plan: PlanNode, root: Path) -> list[tuple[Any, ...]]:
    with locked_connection(root) as engine:
        return build(engine, parse_plan(plan.model_dump_json()), root).fetchall()


class Runner:
    """A sandbox that is a function of the input table; records what it was given."""

    def __init__(self, root: Path, make: Any = None) -> None:
        self.root = root
        self.make = make
        self.calls: list[dict[str, Any]] = []
        self.released: list[Path] = []

    async def run(self, *, input_file: Path, code: str, parameters: Mapping[str, object]) -> Path:
        table = pq.read_table(input_file)
        self.calls.append(
            {
                "rows": table.num_rows,
                "columns": table.column_names,
                "code": code,
                "params": dict(parameters),
            }
        )
        out = self.root / f"returned-{len(self.calls)}.parquet"
        if self.make is not None:
            self.make(out, table)
        else:
            pq.write_table(table.append_column("doubled", pc.multiply(table["id"], 2)), out)
        return out

    async def release(self, result: Path) -> None:
        self.released.append(result)


def plan_with_cut(extract: tuple[ExtractSource, Path]) -> tuple[PlanNode, dict[str, PythonJob]]:
    registry = registry_with_fixtures()
    steps = [
        {
            "id": "s_aaaaaa",
            "type": "fixture.filter",
            "type_version": 1,
            "enabled": True,
            "params": {"column": "grp", "equals": 1},
        },
        {
            "id": "s_bbbbbb",
            "type": "code.python",
            "type_version": 1,
            "enabled": True,
            "params": {},
            "code": "return df",
        },
        {
            "id": "s_cccccc",
            "type": "fixture.limit",
            "type_version": 1,
            "enabled": True,
            "params": {"count": 2},
        },
    ]
    composed = compose(
        registry,
        steps,
        {"orders": Relation(Scan(source=extract[0]), COLUMNS)},
        recipe_parameters={"Region": "north"},
    )
    return composed.plan, composed.python_jobs


@pytest.mark.req("FR-PREP-047")
@pytest.mark.anyio
async def test_the_plan_goes_on_from_the_file_the_sandbox_returned(
    extract: tuple[ExtractSource, Path],
) -> None:
    _, root = extract
    plan, jobs = plan_with_cut(extract)
    runner = Runner(root)
    cut = await run_cuts(plan, jobs, write=write_plan(root), runner=runner, root=root)
    try:
        assert "materialise" not in cut.plan.model_dump_json()
        # The sandbox saw the rows of the steps before the cut, and nothing else.
        assert runner.calls == [
            {
                "rows": 4,
                "columns": list(COLUMNS),
                "code": "return df",
                "params": {"Region": "north"},
            }
        ]
        result = rows(cut.plan, root)
        assert isinstance(cut.plan, Limit)
        assert [r[0] for r in result] == [1, 6]
        assert [r[-1] for r in result] == [2, 12]  # the column the Python step added
    finally:
        cut.discard()
    assert not any(p.exists() for p in cut.folders)


@pytest.mark.req("FR-PREP-047")
@pytest.mark.anyio
async def test_the_input_given_to_the_sandbox_is_the_result_of_the_plan_before_the_cut(
    extract: tuple[ExtractSource, Path],
) -> None:
    _, root = extract
    seen: list[list[tuple[Any, ...]]] = []

    def make(out: Path, table: pa.Table) -> None:
        seen.append(sorted(zip(*(table[c].to_pylist() for c in table.column_names), strict=True)))
        pq.write_table(table, out)

    plan, jobs = plan_with_cut(extract)
    cut = await run_cuts(plan, jobs, write=write_plan(root), runner=Runner(root, make), root=root)
    cut.discard()
    with duckdb.connect(":memory:") as engine:
        path = root / extract[0].files[0]
        expected = engine.sql(
            f"select * from read_parquet('{path}') where grp = 1 order by id"
        ).fetchall()
    assert seen == [expected]


@pytest.mark.req("FR-PREP-047")
@pytest.mark.anyio
async def test_two_cuts_run_in_order_the_second_on_the_result_of_the_first(
    extract: tuple[ExtractSource, Path],
) -> None:
    _, root = extract
    inner = Materialise(input=Scan(source=extract[0]), purpose="s_aaaaaa")
    outer = Materialise(input=Limit(input=inner, count=5), purpose="s_bbbbbb")
    jobs = {"s_aaaaaa": PythonJob(1, "a", {}), "s_bbbbbb": PythonJob(2, "b", {})}
    runner = Runner(root, lambda out, table: pq.write_table(table, out))
    cut = await run_cuts(outer, jobs, write=write_plan(root), runner=runner, root=root)
    cut.discard()
    assert [c["code"] for c in runner.calls] == ["a", "b"]
    assert [c["rows"] for c in runner.calls] == [20, 5]


# --- What comes back is data, checked, never trusted ------------------------------------------


def _symlink(out: Path, table: pa.Table) -> None:
    real = out.with_name("real.parquet")
    pq.write_table(table, real)
    os.symlink(real, out)


def _columns(table: pa.Table, names: list[str]) -> pa.Table:
    return pa.Table.from_arrays([table["id"]] * len(names), names=names)


BAD_FILES: dict[str, Any] = {
    "not parquet": lambda out, table: out.write_bytes(b"this is not parquet at all"),
    "empty file": lambda out, table: out.write_bytes(b""),
    "magic only": lambda out, table: out.write_bytes(b"PAR1PAR1"),
    "no columns": lambda out, table: pq.write_table(pa.table({}), out),
    "duplicate columns": lambda out, table: pq.write_table(_columns(table, ["a", "A"]), out),
    "empty column name": lambda out, table: pq.write_table(_columns(table, [""]), out),
    "nested": lambda out, table: pq.write_table(pa.table({"a": [[1], [2]]}), out),
    "struct": lambda out, table: pq.write_table(pa.table({"a": [{"x": 1}]}), out),
    "too many rows": lambda out, table: pq.write_table(pa.table({"a": list(range(50))}), out),
    "decimal256": lambda out, table: pq.write_table(
        pa.table({"a": pa.array([decimal.Decimal("1.5")], pa.decimal256(50, 1))}), out
    ),
    "duration": lambda out, table: pq.write_table(
        pa.table({"a": pa.array([datetime.timedelta(seconds=5)], pa.duration("us"))}), out
    ),
    "time64 ns": lambda out, table: pq.write_table(
        pa.table({"a": pa.array([datetime.time(1, 2, 3)], pa.time64("ns"))}), out
    ),
    "footer length beyond the cap": lambda out, table: out.write_bytes(
        b"PAR1" + b"\0" * 100 + (2**31 - 1).to_bytes(4, "little") + b"PAR1"
    ),
    "symlink": _symlink,
    "directory": lambda out, table: out.mkdir(),
    "huge": lambda out, table: pq.write_table(
        pa.table({"a": [os.urandom(50).hex() for _ in range(500)]}), out
    ),
}


def bad_file(kind: str) -> Any:
    return BAD_FILES[kind]


@pytest.mark.req("FR-PREP-047")
@pytest.mark.req("NFR-SEC-009")
@pytest.mark.anyio
@pytest.mark.parametrize(
    "kind",
    [
        "not parquet",
        "empty file",
        "magic only",
        "no columns",
        "duplicate columns",
        "empty column name",
        "nested",
        "struct",
        "too many rows",
        "symlink",
        "directory",
        "huge",
    ],
)
async def test_a_file_that_is_not_a_plain_table_is_refused_on_the_step(
    extract: tuple[ExtractSource, Path], kind: str
) -> None:
    _, root = extract
    plan, jobs = plan_with_cut(extract)
    limits = Limits(max_bytes=2000, max_rows=40, max_columns=100)
    with pytest.raises(ValidationFailedError) as raised:
        await run_cuts(
            plan,
            jobs,
            write=write_plan(root),
            runner=Runner(root, bad_file(kind)),
            root=root,
            limits=limits,
        )
    assert [(p.path, p.code) for p in raised.value.problems] == [
        ("/steps/1/code", "python_invalid_result")
    ]
    # Nothing of the failed run stays in the extract folders.
    assert [p for p in (root / "extracts").iterdir() if p.name != str(extract[0].dataset_id)] == []


@pytest.mark.req("FR-PREP-047")
def test_check_returned_gives_the_columns_of_a_good_table(tmp_path: Path) -> None:
    path = tmp_path / "ok.parquet"
    pq.write_table(pa.table({"a": [1], "b": ["x"], "c": [1.5], "d": [True], "e": [None]}), path)
    assert check_returned(path, Limits()) == ["a", "b", "c", "d", "e"]


@pytest.mark.req("FR-PREP-047")
@pytest.mark.anyio
@pytest.mark.parametrize("code", ["python_failed", "python_limit", "python_unavailable"])
async def test_a_failure_of_the_sandbox_is_reported_on_the_step(
    extract: tuple[ExtractSource, Path], code: str
) -> None:
    _, root = extract
    plan, jobs = plan_with_cut(extract)

    class Failing:
        async def run(self, **_: object) -> Path:
            raise CodeStepError(code, line=3)

        async def release(self, result: Path) -> None:
            return None

    with pytest.raises(ValidationFailedError) as raised:
        await run_cuts(plan, jobs, write=write_plan(root), runner=Failing(), root=root)
    problem = raised.value.problems[0]
    assert (problem.path, problem.code) == ("/steps/1/code", code)
    assert [p for p in (root / "extracts").iterdir() if p.name != str(extract[0].dataset_id)] == []


@pytest.mark.req("FR-PREP-047")
@pytest.mark.anyio
async def test_a_failed_line_is_reported_as_a_position_in_the_code(
    extract: tuple[ExtractSource, Path],
) -> None:
    _, root = extract
    plan, jobs = plan_with_cut(extract)
    jobs = {"s_bbbbbb": PythonJob(1, "x = 1\ny = oops\nreturn df", {})}

    class Failing:
        async def run(self, **_: object) -> Path:
            raise CodeStepError("python_failed", line=2)

        async def release(self, result: Path) -> None:
            return None

    with pytest.raises(ValidationFailedError) as raised:
        await run_cuts(plan, jobs, write=write_plan(root), runner=Failing(), root=root)
    position = raised.value.problems[0].position
    assert position is not None
    assert "x = 1\ny = oops\nreturn df"[position.start : position.end] == "y = oops"


@pytest.mark.req("FR-PREP-047")
@pytest.mark.anyio
async def test_a_cut_without_its_job_is_refused(extract: tuple[ExtractSource, Path]) -> None:
    _, root = extract
    plan, _ = plan_with_cut(extract)
    with pytest.raises(ValidationFailedError):
        await run_cuts(plan, {}, write=write_plan(root), runner=Runner(root), root=root)


@pytest.mark.req("FR-PREP-047")
def test_the_types_that_are_accepted_are_read_with_the_values_that_were_written(
    tmp_path: Path,
) -> None:
    path = tmp_path / "ok.parquet"
    table = pa.table(
        {
            "d": pa.array([decimal.Decimal("1.5"), None], pa.decimal128(38, 1)),
            "t": pa.array([datetime.time(1, 2, 3, 4), None], pa.time64("us")),
            "c": pa.array(["x", "y"]).dictionary_encode(),
            "ts": pa.array([datetime.datetime(2024, 5, 6, 7, 8, 9), None], pa.timestamp("us")),
        }
    )
    pq.write_table(table, path)
    assert check_returned(path, Limits()) == ["d", "t", "c", "ts"]
    with duckdb.connect(":memory:") as engine:
        read = engine.execute("select d, t, c, ts from read_parquet(?)", [str(path)]).fetchall()
    assert read == [
        (
            decimal.Decimal("1.5"),
            datetime.time(1, 2, 3, 4),
            "x",
            datetime.datetime(2024, 5, 6, 7, 8, 9),
        ),
        (None, None, "y", None),
    ]


@pytest.mark.req("FR-PREP-047")
@pytest.mark.anyio
async def test_scratch_folders_of_runs_that_never_ended_are_swept_when_a_run_starts(
    extract: tuple[ExtractSource, Path],
) -> None:
    _, root = extract
    orphan = uuid.uuid4()
    scratch = root / "code" / "cuts" / "dead"
    (root / "extracts" / str(orphan) / "1").mkdir(parents=True)
    scratch.mkdir(parents=True)
    (scratch / "extract").write_text(str(orphan))
    old = datetime.datetime.now().timestamp() - 3 * 86400
    os.utime(scratch, (old, old))
    recent = root / "code" / "cuts" / "alive"
    recent.mkdir()
    plan, jobs = plan_with_cut(extract)
    cut = await run_cuts(plan, jobs, write=write_plan(root), runner=Runner(root), root=root)
    cut.discard()
    assert not scratch.exists()
    assert not (root / "extracts" / str(orphan)).exists()
    assert recent.exists()


@pytest.mark.req("FR-PREP-047")
@pytest.mark.anyio
async def test_a_crash_after_the_result_folder_exists_leaves_the_marker_that_names_it(
    extract: tuple[ExtractSource, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, root = extract
    plan, jobs = plan_with_cut(extract)
    monkeypatch.setattr("datalab_query.planner.materialise.shutil.rmtree", lambda *a, **k: None)
    monkeypatch.setattr("datalab_query.planner.materialise.os.link", _boom)
    monkeypatch.setattr("datalab_query.planner.materialise.shutil.copyfile", _boom)
    with pytest.raises(RuntimeError):
        await run_cuts(plan, jobs, write=write_plan(root), runner=Runner(root), root=root)
    orphans = {p.name for p in (root / "extracts").iterdir()} - {str(extract[0].dataset_id)}
    marked = {m.read_text() for m in (root / "code" / "cuts").glob("*/extract")}
    assert orphans
    assert orphans <= marked


def _boom(*_: object, **__: object) -> None:
    raise RuntimeError("crash")


@pytest.mark.req("FR-PREP-047")
@pytest.mark.anyio
async def test_a_result_in_use_is_renewed_so_the_sweep_leaves_it(
    extract: tuple[ExtractSource, Path],
) -> None:
    _, root = extract
    plan, jobs = plan_with_cut(extract)
    cut = await run_cuts(plan, jobs, write=write_plan(root), runner=Runner(root), root=root)
    old = datetime.datetime.now().timestamp() - 3 * 86400
    for folder in cut.folders:
        os.utime(folder, (old, old))
    cut.renew()
    await run_cuts(plan, jobs, write=write_plan(root), runner=Runner(root), root=root)
    assert all(folder.exists() for folder in cut.folders)
    cut.discard()
