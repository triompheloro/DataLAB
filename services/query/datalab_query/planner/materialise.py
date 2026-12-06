# SPDX-License-Identifier: AGPL-3.0-or-later
"""The cut of a plan at a Python step (sandbox.md, "Data access from a sandbox"; WP-M2-09;
FR-PREP-047, NFR-SEC-009).

A `Materialise` node hands its input to a sandbox and the plan goes on from what comes back:
the query service writes the secured result of the plan below the node as a Parquet file, a task
sandbox of the base image reads it read-only and writes the dataframe it returns as Parquet, and
the plan continues from that file as a scan. The sandbox has no data access of its own and no
network; what it returns is user-produced, so it is checked as data before anything reads it: a
plain file of bounded size, rows and columns, whose Parquet metadata gives flat columns of
distinct, named, supported types. A file that fails is a failure of the step, not of the service.
"""

import asyncio
import contextlib
import os
import shutil
import time
import uuid
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final, Protocol

import pyarrow as pa  # type: ignore[import-untyped]  # pyarrow ships no type stubs
import pyarrow.parquet as pq  # type: ignore[import-untyped]  # pyarrow ships no type stubs
from datalab_common.errors import FieldProblem, Position, ValidationFailedError

from datalab_query.guard.connection import locked_connection
from datalab_query.planner.plan import (
    ExtractSource,
    Materialise,
    PlanNode,
    Scan,
    parse_plan,
)
from datalab_query.planner.recipe import PythonJob
from datalab_query.sqlgen.relation import build

RESULT_CODES: Final = frozenset(
    {"python_failed", "python_limit", "python_unavailable", "python_invalid_result"}
)
MAGIC: Final = b"PAR1"
MAX_NAME_CHARS: Final = 1000
MAX_DECIMAL_PRECISION: Final = 38
# A scratch folder older than this belongs to a run that never ended.
ORPHAN_SECONDS: Final = 24 * 3600
SCRATCH: Final = ("code", "cuts")


@dataclass(frozen=True)
class Limits:
    """What a returned file may be, as data. The size is that of the parser's output."""

    max_bytes: int = (2048 + 64) * 1024 * 1024
    max_rows: int = 100_000_000
    max_columns: int = 1_000
    max_footer_bytes: int = 64 * 1024 * 1024


class CodeStepError(Exception):
    """A Python step did not give a result. `code` is one of `RESULT_CODES`; `line` is the line
    of the step's code where it failed, when the sandbox said."""

    def __init__(self, code: str, line: int | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.line = line


class SandboxRunner(Protocol):
    """The caller's side: starts a task sandbox of the base image with the input mounted
    read-only, waits for it, and returns the file it wrote (which stays until `release`)."""

    async def run(self, *, input_file: Path, code: str, parameters: Mapping[str, object]) -> Path:
        """Raises CodeStepError."""
        ...

    async def release(self, result: Path) -> None: ...


PlanWriter = Callable[[PlanNode, Path], Awaitable[None]]


def _read_folders(plan: PlanNode, root: Path) -> list[Path]:
    """The version folders of the extracts a plan scans: all it may read."""
    found: dict[str, Path] = {}
    pending: list[object] = [plan]
    while pending:
        node = pending.pop()
        if isinstance(node, Scan) and isinstance(node.source, ExtractSource):
            source = node.source
            found[f"{source.dataset_id}/{source.version}"] = (
                root / "extracts" / str(source.dataset_id) / str(source.version)
            )
        pending.extend(
            child
            for name in ("input", "left", "right")
            if (child := getattr(node, name, None)) is not None
        )
        pending.extend(getattr(node, "inputs", ()))
    return list(found.values())


def write_plan(root: Path) -> PlanWriter:
    """The writer of a plan's result as Parquet, run by the query service itself on its locked
    connection, which may read the folders of the extracts the plan scans and write the folder
    of the file, nothing else. The plan it is given has been secured already (WP-M2-13)."""

    def write(plan: PlanNode, path: Path) -> None:
        allowed = [*_read_folders(plan, root), path.parent]
        with locked_connection(root, allowed=allowed) as engine:
            relation = build(engine, parse_plan(plan.model_dump_json()), root)
            relation.write_parquet(str(path), compression="zstd")

    async def run(plan: PlanNode, path: Path) -> None:
        await asyncio.to_thread(write, plan, path)

    return run


def _flat(kind: pa.DataType) -> bool:
    """A plain column type that the engine reads with the values that were written: decimals
    up to 38 digits (not 256 bits), times in microseconds or coarser, no duration."""
    if pa.types.is_dictionary(kind):
        return _flat(kind.value_type)
    if pa.types.is_decimal(kind):
        return bool(pa.types.is_decimal128(kind) and kind.precision <= MAX_DECIMAL_PRECISION)
    if pa.types.is_time64(kind):
        return str(kind.unit) == "us"
    supported = (
        pa.types.is_boolean, pa.types.is_integer, pa.types.is_floating, pa.types.is_string,
        pa.types.is_large_string, pa.types.is_date, pa.types.is_timestamp, pa.types.is_time32,
        pa.types.is_null,
    )  # fmt: skip
    return bool(any(check(kind) for check in supported))


def check_returned(path: Path, limits: Limits) -> list[str]:
    """The column names of a returned file that is a plain table; raises CodeStepError
    (`python_invalid_result`) for anything else. Only the file's metadata is read here."""
    invalid = CodeStepError("python_invalid_result")
    try:
        status = path.lstat()
        if not path.is_file() or path.is_symlink() or not 12 <= status.st_size <= limits.max_bytes:
            raise invalid
        with path.open("rb") as handle:
            head = handle.read(4)
            handle.seek(-8, os.SEEK_END)
            footer = handle.read(8)
        # The footer's length is read first and capped, before a library parses the footer.
        length = int.from_bytes(footer[:4], "little")
        if head != MAGIC or footer[4:] != MAGIC or length > limits.max_footer_bytes:
            raise invalid
        metadata = pq.read_metadata(path)
        if (
            metadata.num_rows > limits.max_rows
            or not 1 <= metadata.num_columns <= limits.max_columns
        ):
            raise invalid
        schema = pq.read_schema(path)
    except OSError, pa.ArrowException:
        raise invalid from None
    names = [field.name for field in schema]
    folded = {name.lower() for name in names}
    if (
        len(folded) != len(names)
        or any(not name or len(name) > MAX_NAME_CHARS for name in names)
        or not all(_flat(field.type) for field in schema)
    ):
        raise invalid
    return names


@dataclass
class CutResult:
    """The plan with every cut replaced by a scan of the returned file, and the folders the
    scans read, which the caller removes with `discard` once the plan has run."""

    plan: PlanNode
    folders: list[Path] = field(default_factory=list)

    def renew(self) -> None:
        """Touch the scratch folders: a result that is still in use is not an orphan, however
        long the run lasts."""
        for folder in self.folders:
            with contextlib.suppress(OSError):
                os.utime(folder)

    def discard(self) -> None:
        for folder in self.folders:
            shutil.rmtree(folder, ignore_errors=True)


def _innermost(plan: PlanNode) -> Materialise | None:
    """The first cut with no cut below it, children before parents."""
    seen: set[int] = set()
    pending: list[tuple[object, bool]] = [(plan, False)]
    while pending:
        node, expanded = pending.pop()
        if expanded:
            if isinstance(node, Materialise):
                return node
            continue
        if id(node) in seen:
            continue
        seen.add(id(node))
        pending.append((node, True))
        children = [
            child
            for name in ("input", "left", "right")
            if (child := getattr(node, name, None)) is not None
        ]
        children += list(getattr(node, "inputs", ()))
        pending.extend((child, False) for child in reversed(children))
    return None


def _replace(
    node: PlanNode, target: Materialise, replacement: PlanNode, memo: dict[int, PlanNode]
) -> PlanNode:
    if node is target:
        return replacement
    if id(node) in memo:
        return memo[id(node)]
    updates: dict[str, object] = {}
    for name in ("input", "left", "right"):
        child = getattr(node, name, None)
        if child is not None:
            changed = _replace(child, target, replacement, memo)
            if changed is not child:
                updates[name] = changed
    inputs = getattr(node, "inputs", None)
    if inputs:
        changed_inputs = tuple(_replace(child, target, replacement, memo) for child in inputs)
        if any(new is not old for new, old in zip(changed_inputs, inputs, strict=True)):
            updates["inputs"] = changed_inputs
    result: PlanNode = node.model_copy(update=updates) if updates else node
    memo[id(node)] = result
    return result


def _position(code: str, line: int | None) -> Position | None:
    if line is None or line < 1:
        return None
    start = 0
    for number, text in enumerate(code.split("\n"), start=1):
        if number == line:
            return Position(start, start + len(text))
        start += len(text) + 1
    return None


def _failure(job: PythonJob, error: CodeStepError) -> ValidationFailedError:
    problem = FieldProblem(
        f"/steps/{job.index}/code", error.code, error.code, _position(job.code, error.line)
    )
    return ValidationFailedError(problems=(problem,))


def sweep_orphans(root: Path, now: float | None = None) -> None:
    """Remove the scratch folders of runs that never ended (a crash), with the result extract
    each names. Only folders older than `ORPHAN_SECONDS` go: a run that is going on is never
    touched."""
    base = root.joinpath(*SCRATCH)
    if not base.is_dir():
        return
    limit = (time.time() if now is None else now) - ORPHAN_SECONDS
    for folder in base.iterdir():
        try:
            if folder.is_symlink() or not folder.is_dir() or folder.stat().st_mtime > limit:
                continue
            marker = folder / "extract"
            if marker.is_file():
                dataset = uuid.UUID(marker.read_text(encoding="utf-8").strip())
                shutil.rmtree(root / "extracts" / str(dataset), ignore_errors=True)
            shutil.rmtree(folder, ignore_errors=True)
        except OSError, ValueError:
            continue


async def run_cuts(
    plan: PlanNode,
    jobs: Mapping[str, PythonJob],
    *,
    write: PlanWriter,
    runner: SandboxRunner,
    root: Path,
    limits: Limits = Limits(),
) -> CutResult:
    """Run every cut of `plan`, innermost first, and return the plan that goes on from the files
    the sandboxes returned. A failure of a sandbox or an invalid file is a
    `ValidationFailedError` at `/steps/<index>/code`; nothing of the run stays behind."""
    result = CutResult(plan)
    await asyncio.to_thread(sweep_orphans, root)
    try:
        while (cut := _innermost(result.plan)) is not None:
            job = jobs.get(cut.purpose)
            if job is None:
                raise ValidationFailedError(
                    problems=(FieldProblem("/steps", "missing", "missing"),)
                )
            scan = await _run_one(
                cut, job, result, write=write, runner=runner, root=root, limits=limits
            )
            result.plan = _replace(result.plan, cut, scan, {})
            result.renew()
    except BaseException:
        result.discard()
        raise
    return result


async def _run_one(
    cut: Materialise,
    job: PythonJob,
    result: CutResult,
    *,
    write: PlanWriter,
    runner: SandboxRunner,
    root: Path,
    limits: Limits,
) -> Scan:
    scratch = root.joinpath(*SCRATCH, uuid.uuid4().hex)
    scratch.mkdir(parents=True, mode=0o755)
    result.folders.append(scratch)
    input_file = scratch / "input.parquet"
    await write(cut.input, input_file)
    input_file.chmod(0o644)
    try:
        returned = await runner.run(input_file=input_file, code=job.code, parameters=job.parameters)
    except CodeStepError as error:
        raise _failure(job, error) from None
    try:
        check_returned(returned, limits)
    except CodeStepError as error:
        await runner.release(returned)
        raise _failure(job, error) from None
    dataset = uuid.uuid4()
    # The marker comes first, so that a crash after the folder exists leaves a way to find it.
    (scratch / "extract").write_text(str(dataset), encoding="utf-8")
    result.folders.append(root / "extracts" / str(dataset))
    folder = root / "extracts" / str(dataset) / "1"
    folder.mkdir(parents=True)
    target = folder / "part-0.parquet"
    try:
        os.link(returned, target, follow_symlinks=False)
    except OSError:
        shutil.copyfile(returned, target)
    await runner.release(returned)
    input_file.unlink(missing_ok=True)
    key = f"extracts/{dataset}/1/part-0.parquet"
    return Scan(source=ExtractSource(dataset_id=dataset, version=1, files=(key,)))
