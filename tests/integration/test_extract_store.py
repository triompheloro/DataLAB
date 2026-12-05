# SPDX-License-Identifier: AGPL-3.0-or-later
"""The extract store on a real PostgreSQL and real Parquet files (WP-M2-02).

Atomic switch, a killed build, incremental build with hard links, statistics, retention and pins,
and readers during a switch. Parquet is read through the query service, as everything is
(NFR-PERF-013).
"""

import asyncio
import os
import signal
import subprocess
import sys
import textwrap
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import pyarrow as pa  # type: ignore[import-untyped]  # pyarrow ships no type stubs
import pyarrow.compute as pc  # type: ignore[import-untyped]  # pyarrow ships no type stubs
import pytest
from datalab_api.catalogue.service import ExtractVersions
from datalab_api.db import migrate, tables
from datalab_common import layout
from datalab_common.clock import ManualClock
from datalab_common.errors import ConflictError, NotFoundError, ValidationFailedError
from datalab_common.query_context import QueryContext
from datalab_common.storage import INCOMING, LocalStorage
from datalab_common.testing_postgres import ScratchDatabase
from datalab_query.executor import ExecutorConfig, QueryService
from datalab_query.extracts.store import ExtractStore, NewVersion
from datalab_query.planner.plan import ExtractSource, QueryRequest, Scan
from sqlalchemy import insert, select, text

pytestmark = pytest.mark.anyio

RETENTION = timedelta(days=30)
DAY = timedelta(days=1)
SCHEMA = pa.schema([("id", pa.int64()), ("grp", pa.int64()), ("label", pa.string())])
USER = uuid.UUID("00000000-0000-4000-8000-000000000001")


def table(start: int, count: int) -> pa.Table:
    ids = list(range(start, start + count))
    return pa.table(
        {"id": ids, "grp": [i % 5 for i in ids], "label": [f"row-{i}" for i in ids]}, schema=SCHEMA
    )


def batches(start: int, count: int) -> list[pa.RecordBatch]:
    return list(table(start, count).to_batches(max_chunksize=500))


@dataclass
class World:
    database: ScratchDatabase
    root: Path
    storage: LocalStorage
    registry: ExtractVersions
    store: ExtractStore
    clock: ManualClock
    dataset_id: uuid.UUID
    workspace_id: uuid.UUID
    query: QueryService

    async def build(self, start: int, count: int, *, keep: tuple[int, ...] = ()) -> int:
        built = await self.store.build_from_batches(
            self.dataset_id, SCHEMA, batches(start, count), keep=keep
        )
        return built.number

    async def ids(self, source: ExtractSource) -> list[int]:
        """The ids a scan of a version returns, sorted (read by a worker of the query service)."""
        return await asyncio.to_thread(self._ids, source)

    def _ids(self, source: ExtractSource) -> list[int]:
        request = QueryRequest(
            query_id=uuid.uuid4(),
            context=QueryContext(user_id=USER, workspace_id=self.workspace_id),
            plan=Scan(source=source, columns=("id",)),
        )
        found = [
            value
            for batch in self.query.submit(request).batches()
            for value in batch.column("id").to_pylist()
        ]
        return sorted(found)

    async def audit(self) -> list[tuple[str, dict[str, object]]]:
        async with self.database.transaction() as connection:
            rows = await connection.execute(
                select(tables.audit_event.c.event, tables.audit_event.c.details).order_by(
                    tables.audit_event.c.seq
                )
            )
            return [(row.event, row.details) for row in rows]

    def folders(self) -> list[str]:
        base = self.root / "extracts" / str(self.dataset_id)
        return sorted(path.name for path in base.iterdir()) if base.is_dir() else []

    def leftovers(self) -> list[Path]:
        """Files of builds under way or abandoned (lock files excluded)."""
        return [
            path
            for path in (self.root / INCOMING).rglob("*")
            if path.is_file() and path.parent != self.root / INCOMING
        ]


@pytest.fixture
async def world(
    database: ScratchDatabase, clock: ManualClock, tmp_path: Path
) -> AsyncIterator[World]:
    await migrate.upgrade(database.engine)
    workspace_id, dataset_id, owner = uuid.uuid7(), uuid.uuid7(), uuid.uuid7()
    async with database.transaction() as connection:
        await connection.execute(
            insert(tables.user).values(
                id=owner, email="o@example.org", display_name="o", subject="o", origin="local"
            )
        )
        await connection.execute(insert(tables.workspace).values(id=workspace_id, name="w"))
        await connection.execute(
            insert(tables.object_).values(
                id=dataset_id,
                workspace_id=workspace_id,
                type="dataset",
                name="d",
                owner_id=owner,
            )
        )
        await connection.execute(insert(tables.dataset).values(id=dataset_id))
    root = tmp_path / "storage"
    storage = LocalStorage(root)
    registry = ExtractVersions(database.runtime(), clock, RETENTION)
    store = ExtractStore(storage, registry, row_group_rows=500, rows_per_file=1000)
    config = ExecutorConfig(
        storage_root=root,
        spill_path=tmp_path / "spill",
        workers=2,
        threads=1,
        memory_mb=400,
        spill_mb=2048,
        per_user_limit=8,
        time_budget_seconds=60.0,
        batch_rows=1000,
        cancel_grace_seconds=0.5,
    )
    with QueryService(config) as query:
        yield World(
            database, root, storage, registry, store, clock, dataset_id, workspace_id, query
        )
    storage.close()


# --- Acceptance criterion 1: a reader sees one whole version -----------------------------


@pytest.mark.req("FR-PREP-063")
async def test_a_reader_opened_before_the_switch_keeps_reading_the_previous_version(
    world: World,
) -> None:
    assert await world.store.open(world.dataset_id) is None
    await world.build(0, 100)
    before = await world.store.open(world.dataset_id)
    assert before is not None
    await world.build(1000, 250)
    after = await world.store.open(world.dataset_id)
    assert after is not None
    assert (before.version, after.version) == (1, 2)
    assert await world.ids(before) == list(range(100))
    assert await world.ids(after) == list(range(1000, 1250))


@pytest.mark.req("FR-PREP-063")
async def test_no_reader_sees_the_new_version_before_it_is_switched(world: World) -> None:
    await world.build(0, 100)
    published, release = asyncio.Event(), asyncio.Event()

    class Holding(ExtractVersions):
        """The registry, stopped after the folder is in place and before the commit."""

        async def switch(
            self,
            dataset_id: uuid.UUID,
            version: NewVersion,
            *,
            expected: int | None,
            publish: Callable[[int], Awaitable[str]],
        ) -> int:
            async def hold(number: int) -> str:
                prefix = await publish(number)
                published.set()
                await release.wait()
                return prefix

            return await super().switch(dataset_id, version, expected=expected, publish=hold)

    holding_registry = Holding(world.database.runtime(), world.clock, RETENTION)
    holding = ExtractStore(world.storage, holding_registry, row_group_rows=500, rows_per_file=1000)
    build = asyncio.create_task(
        holding.build_from_batches(world.dataset_id, SCHEMA, batches(1000, 300))
    )
    await asyncio.wait_for(published.wait(), 30)
    # The folder of version 2 exists, whole, and no reader can name it.
    assert world.folders() == ["1", "2"]
    seen = await world.store.open(world.dataset_id)
    assert seen is not None
    assert seen.version == 1
    assert await world.ids(seen) == list(range(100))
    release.set()
    assert (await build).number == 2
    now = await world.store.open(world.dataset_id)
    assert now is not None
    assert await world.ids(now) == list(range(1000, 1300))


# --- Acceptance criterion 2: a failed or killed build leaves the previous version --------


@pytest.mark.req("FR-PREP-063")
async def test_a_build_that_fails_leaves_the_previous_version_current(world: World) -> None:
    await world.build(0, 100)

    def failing() -> Iterator[pa.RecordBatch]:
        yield from batches(1000, 1500)
        raise RuntimeError("the source went away")

    with pytest.raises(RuntimeError, match="went away"):
        await world.store.build_from_batches(world.dataset_id, SCHEMA, failing())
    current = await world.store.open(world.dataset_id)
    assert current is not None
    assert current.version == 1
    assert await world.ids(current) == list(range(100))
    assert world.folders() == ["1"]
    assert world.leftovers() == []
    assert [event for event, _ in await world.audit()] == ["data.written"]
    # The number was not burned: the next build is version 2.
    assert await world.build(2000, 10) == 2


@pytest.mark.req("FR-PREP-063")
async def test_a_switch_that_fails_after_the_folder_is_in_place_leaves_no_version(
    world: World,
) -> None:
    await world.build(0, 100)

    class Failing(ExtractVersions):
        async def switch(
            self,
            dataset_id: uuid.UUID,
            version: NewVersion,
            *,
            expected: int | None,
            publish: Callable[[int], Awaitable[str]],
        ) -> int:
            await publish(2)
            raise RuntimeError("the database went away")

    failing_registry = Failing(world.database.runtime(), world.clock, RETENTION)
    failing = ExtractStore(world.storage, failing_registry, row_group_rows=500)
    with pytest.raises(RuntimeError, match="database"):
        await failing.build_from_batches(world.dataset_id, SCHEMA, batches(1000, 50))
    assert world.folders() == ["1"]
    assert await world.registry.current(world.dataset_id) == 1


CHILD = textwrap.dedent(
    """
    import asyncio, os, signal, sys, time, uuid
    from pathlib import Path
    import pyarrow as pa
    from datalab_common.storage import LocalStorage
    from datalab_query.extracts.store import ExtractStore

    root, dataset = Path(sys.argv[1]), uuid.UUID(sys.argv[2])
    mode, marker = sys.argv[3], sys.argv[4]
    schema = pa.schema([("id", pa.int64())])

    class Registry:
        async def current(self, dataset_id):
            return 1

        async def switch(self, dataset_id, version, *, expected, publish):
            await publish(2)
            os.kill(os.getpid(), signal.SIGKILL)  # killed after the rename, before the commit

    def stream():
        for start in range(0, 6000, 500):
            yield pa.record_batch([pa.array(range(start, start + 500), pa.int64())], schema=schema)
        if mode == "during":
            Path(marker).write_text("writing")
            time.sleep(600)

    store = ExtractStore(LocalStorage(root), Registry(), row_group_rows=500, rows_per_file=1000)
    asyncio.run(store.build_from_batches(dataset, schema, stream()))
    """
)


def run_child(world: World, mode: str, marker: Path) -> subprocess.Popen[bytes]:
    return subprocess.Popen(  # noqa: S603 - this interpreter and a fixed script
        [
            sys.executable,
            "-I",
            "-c",
            CHILD,
            str(world.root),
            str(world.dataset_id),
            mode,
            str(marker),
        ]
    )


@pytest.mark.req("FR-PREP-063")
async def test_a_process_killed_during_a_build_leaves_the_previous_version_current(
    world: World, tmp_path: Path
) -> None:
    await world.build(0, 100)
    marker = tmp_path / "marker"
    child = run_child(world, "during", marker)
    try:
        deadline = asyncio.get_event_loop().time() + 60
        while not marker.exists():
            assert child.poll() is None, "the child stopped before it was killed"
            assert asyncio.get_event_loop().time() < deadline
            await asyncio.sleep(0.05)
        # Parquet files of the unfinished version are on disk, outside the key space.
        assert world.leftovers() != []
        child.send_signal(signal.SIGKILL)
        child.wait()
    finally:
        child.kill()
    assert world.folders() == ["1"]
    current = await world.store.open(world.dataset_id)
    assert current is not None
    assert current.version == 1
    assert await world.ids(current) == list(range(100))
    # The next instance of the storage removes the abandoned files, and builds go on.
    LocalStorage(world.root).close()
    assert world.leftovers() == []
    assert await world.build(5000, 20) == 2


@pytest.mark.req("FR-PREP-063")
async def test_a_process_killed_after_the_rename_leaves_a_folder_that_a_sweep_removes(
    world: World, tmp_path: Path
) -> None:
    await world.build(0, 100)
    child = run_child(world, "after", tmp_path / "unused")
    assert child.wait(timeout=120) == -signal.SIGKILL
    # The folder is complete but no version names it: no reader can reach it.
    assert world.folders() == ["1", "2"]
    current = await world.store.open(world.dataset_id)
    assert current is not None
    assert current.version == 1
    assert await world.store.sweep(world.dataset_id) == 1
    assert world.folders() == ["1"]
    assert [event for event, _ in await world.audit()] == ["data.written"]


@pytest.mark.req("FR-PREP-063")
async def test_a_build_takes_the_place_of_the_folder_a_killed_build_left(
    world: World, tmp_path: Path
) -> None:
    await world.build(0, 100)
    assert run_child(world, "after", tmp_path / "unused").wait(timeout=120) == -signal.SIGKILL
    assert world.folders() == ["1", "2"]
    assert await world.build(7000, 40) == 2
    source = await world.store.open(world.dataset_id)
    assert source is not None
    assert await world.ids(source) == list(range(7000, 7040))


@pytest.mark.req("FR-PREP-063")
async def test_a_switch_whose_base_is_no_longer_current_is_refused(world: World) -> None:
    await world.build(0, 100)
    await world.build(100, 100)
    unused = NewVersion(0, 0, [], {})

    async def publish(number: int) -> str:
        raise AssertionError("a refused switch publishes nothing")

    with pytest.raises(ConflictError):
        await world.registry.switch(world.dataset_id, unused, expected=1, publish=publish)
    assert await world.registry.current(world.dataset_id) == 2
    assert world.folders() == ["1", "2"]
    assert [event for event, _ in await world.audit()] == ["data.written", "data.written"]


@pytest.mark.req("FR-PREP-063")
async def test_a_version_of_an_unknown_dataset_is_refused(world: World) -> None:
    with pytest.raises(NotFoundError):
        await world.store.build_from_batches(uuid.uuid7(), SCHEMA, batches(0, 10))
    assert world.leftovers() == []


# --- Acceptance criterion 3: incremental build -------------------------------------------


def inode(world: World, version: int, part: int) -> tuple[int, int]:
    status = os.stat(world.root / layout.extract_part(world.dataset_id, version, part))
    return status.st_ino, status.st_nlink


@pytest.mark.req("FR-PREP-065")
async def test_an_incremental_build_shares_unchanged_files_and_adds_the_new_rows(
    world: World,
) -> None:
    await world.build(0, 2500)  # parts 0, 1, 2 (1000 rows a file)
    assert await world.store.parts(world.dataset_id) == [0, 1, 2]
    assert await world.build(2500, 700, keep=(0, 1, 2)) == 2
    for part in (0, 1, 2):
        assert inode(world, 1, part)[0] == inode(world, 2, part)[0]
        assert inode(world, 2, part)[1] == 2
    assert await world.store.parts(world.dataset_id) == [0, 1, 2, 3]
    assert inode(world, 2, 3)[1] == 1
    latest = await world.store.open(world.dataset_id)
    assert latest is not None
    assert await world.ids(latest) == list(range(3200))
    # The previous version still returns what it did.
    previous = await world.store.source(world.dataset_id, 1)
    assert await world.ids(previous) == list(range(2500))
    versions = {
        version.number: version for version in await world.registry.versions(world.dataset_id)
    }
    assert versions[2].row_count == 3200


@pytest.mark.req("FR-PREP-065")
async def test_an_incremental_build_may_drop_the_files_it_does_not_keep(world: World) -> None:
    await world.build(0, 2500)
    assert await world.build(9000, 100, keep=(0,)) == 2
    latest = await world.store.open(world.dataset_id)
    assert latest is not None
    assert await world.ids(latest) == [*range(1000), *range(9000, 9100)]


@pytest.mark.req("FR-PREP-065")
async def test_an_incremental_build_refuses_what_cannot_be_shared(world: World) -> None:
    with pytest.raises(ValidationFailedError):  # no previous version
        await world.build(0, 10, keep=(0,))
    await world.build(0, 1500)
    with pytest.raises(ValidationFailedError):  # a part that does not exist
        await world.build(0, 10, keep=(0, 7))
    with pytest.raises(ValidationFailedError):  # a part twice
        await world.build(0, 10, keep=(0, 0))
    other = pa.schema([("id", pa.int64()), ("grp", pa.string()), ("label", pa.string())])
    changed = pa.table({"id": [1], "grp": ["x"], "label": ["y"]}, schema=other)
    with pytest.raises(ValidationFailedError):  # new rows of another schema
        await world.store.build_from_batches(
            world.dataset_id, other, changed.to_batches(), keep=(0,)
        )
    assert world.folders() == ["1"]
    assert world.leftovers() == []
    assert await world.registry.current(world.dataset_id) == 1


# --- Acceptance criterion 4: statistics --------------------------------------------------


def expected_statistics(data: pa.Table) -> dict[str, dict[str, object]]:
    found: dict[str, dict[str, object]] = {}
    for name in data.column_names:
        column = data.column(name)
        low_high = pc.min_max(column)
        render = (lambda value: str(value).lower()) if pa.types.is_boolean(column.type) else str
        found[name] = {
            "distinct": len(pc.unique(column.drop_null())),
            "null_count": column.null_count,
            "min": None if low_high["min"].as_py() is None else render(low_high["min"].as_py()),
            "max": None if low_high["max"].as_py() is None else render(low_high["max"].as_py()),
        }
    return found


@pytest.mark.req("FR-PREP-063")
async def test_the_statistics_of_a_version_equal_the_values_recomputed_from_its_data(
    world: World,
) -> None:
    count = 2300
    data = pa.table(
        {
            "id": list(range(count)),
            "amount": [None if i % 7 == 0 else i / 4 for i in range(count)],
            "city": [None if i % 11 == 0 else f"c{i % 37}" for i in range(count)],
            "day": [date(2025, 1, 1) + timedelta(days=i % 90) for i in range(count)],
            "flag": [i % 3 == 0 for i in range(count)],
            "tags": [[i, i + 1] for i in range(count)],
        }
    )
    built = await world.store.build_from_batches(
        world.dataset_id, data.schema, data.to_batches(max_chunksize=400)
    )
    (version,) = await world.registry.versions(world.dataset_id)
    assert built.row_count == version.row_count == count
    assert version.statistics["row_count"] == count
    columns = version.statistics["columns"]
    wanted = expected_statistics(data.drop_columns(["tags"]))
    for name, values in wanted.items():
        found = {key: columns[name][key] for key in values}
        assert found == values, name
    # A list has no order: no minimum or maximum, but a count of nulls.
    assert columns["tags"]["min"] is None
    assert columns["tags"]["null_count"] == 0
    assert [column["name"] for column in version.schema] == data.column_names
    source = await world.store.open(world.dataset_id)
    assert source is not None
    on_disk = sum((world.root / key).stat().st_size for key in source.files)
    assert version.bytes == on_disk
    assert len(await world.ids(source)) == count


@pytest.mark.req("FR-PREP-063")
async def test_the_statistics_of_an_incremental_version_cover_old_and_new_rows(
    world: World,
) -> None:
    await world.build(0, 1500)
    await world.build(1500, 500, keep=(0, 1))
    versions = await world.registry.versions(world.dataset_id)
    newest = versions[0]
    assert newest.statistics["columns"]["id"] == {
        "type": "BIGINT",
        "distinct": 2000,
        "null_count": 0,
        "min": "0",
        "max": "1999",
    }
    assert newest.row_count == 2000


@pytest.mark.req("FR-PREP-063")
async def test_a_stream_without_rows_makes_an_empty_version_with_its_schema(world: World) -> None:
    built = await world.store.build_from_batches(world.dataset_id, SCHEMA, [])
    assert built.row_count == 0
    (version,) = await world.registry.versions(world.dataset_id)
    assert version.statistics["columns"]["id"]["min"] is None
    assert version.statistics["columns"]["id"]["distinct"] == 0
    source = await world.store.open(world.dataset_id)
    assert source is not None
    assert await world.ids(source) == []


# --- Acceptance criterion 5: retention, pins, purge --------------------------------------


@pytest.mark.req("FR-PREP-067")
async def test_a_version_past_the_retention_period_is_removed_unless_pinned(
    world: World,
) -> None:
    await world.build(0, 10)  # version 1, pinned by a run
    await world.registry.pin(world.dataset_id, 1)
    await world.build(100, 20)  # version 2
    await world.build(200, 30)  # version 3, current
    assert await world.store.remove_expired(world.dataset_id) == []
    world.clock.advance((RETENTION - DAY).total_seconds())
    assert await world.store.remove_expired(world.dataset_id) == []
    world.clock.advance((2 * DAY).total_seconds())
    assert await world.store.remove_expired(world.dataset_id) == [2]
    assert world.folders() == ["1", "3"]
    pinned = await world.store.source(world.dataset_id, 1)
    assert await world.ids(pinned) == list(range(10))
    listed = {v.number: v for v in await world.registry.versions(world.dataset_id)}
    assert sorted(listed) == [1, 3]
    assert (listed[1].pinned, listed[1].current, listed[1].expires_at) == (True, False, None)
    assert (listed[3].pinned, listed[3].current, listed[3].expires_at) == (False, True, None)
    # Without its pin, a version lives out a full period more.
    await world.registry.unpin(world.dataset_id, 1)
    world.clock.advance((RETENTION - DAY).total_seconds())
    assert await world.store.remove_expired(world.dataset_id) == []
    world.clock.advance((2 * DAY).total_seconds())
    assert await world.store.remove_expired(world.dataset_id) == [1]
    assert world.folders() == ["3"]


@pytest.mark.req("FR-PREP-067")
async def test_the_current_version_is_never_removed(world: World) -> None:
    await world.build(0, 10)
    world.clock.advance((400 * DAY).total_seconds())
    assert await world.store.remove_expired(world.dataset_id) == []
    assert await world.store.purge(world.dataset_id) == []
    current = await world.store.open(world.dataset_id)
    assert current is not None
    assert await world.ids(current) == list(range(10))


@pytest.mark.req("FR-PREP-067")
async def test_a_pinned_version_replaced_by_a_newer_one_keeps_no_expiry(world: World) -> None:
    await world.build(0, 10)
    await world.registry.pin(world.dataset_id, 1)  # pinned while current
    await world.build(100, 10)
    world.clock.advance((400 * DAY).total_seconds())
    assert await world.store.remove_expired(world.dataset_id) == []
    assert world.folders() == ["1", "2"]


@pytest.mark.req("FR-PREP-067")
async def test_a_purge_removes_every_old_version_but_not_the_pinned_or_the_current(
    world: World,
) -> None:
    for start in (0, 100, 200, 300):
        await world.build(start, 10)
    await world.registry.pin(world.dataset_id, 2)
    assert await world.store.purge(world.dataset_id) == [1, 3]
    assert world.folders() == ["2", "4"]
    assert [v.number for v in await world.registry.versions(world.dataset_id)] == [4, 2]
    again = await world.store.purge(world.dataset_id)
    assert again == []


@pytest.mark.req("FR-PREP-067")
async def test_a_purge_removes_the_folders_no_version_names(world: World) -> None:
    await world.build(0, 10)
    await world.build(10, 10)
    await world.registry.release(world.dataset_id, everything=True)  # records gone, files left
    assert world.folders() == ["1", "2"]
    assert await world.store.purge(world.dataset_id) == []
    assert world.folders() == ["2"]


@pytest.mark.req("FR-PREP-067")
async def test_pins_of_something_that_does_not_exist_are_refused(world: World) -> None:
    await world.build(0, 10)
    with pytest.raises(NotFoundError):
        await world.registry.pin(world.dataset_id, 9)
    with pytest.raises(NotFoundError):
        await world.registry.pin(uuid.uuid7(), 1)
    with pytest.raises(NotFoundError):
        await world.registry.unpin(world.dataset_id, 9)
    assert [event for event, _ in await world.audit()] == ["data.written"]


@pytest.mark.req("FR-PREP-063")
async def test_every_change_is_audited_in_its_transaction_without_a_data_value(
    world: World,
) -> None:
    await world.build(0, 10)
    await world.build(10, 20)
    await world.registry.pin(world.dataset_id, 1)
    await world.build(30, 30)
    await world.store.purge(world.dataset_id)
    await world.store.purge(world.dataset_id)  # nothing to remove: no entry
    events = await world.audit()
    assert [event for event, _ in events] == [
        "data.written",
        "data.written",
        "dataset.version_pinned",
        "data.written",
        "object.purged",
    ]
    dataset = str(world.dataset_id)
    assert events[0][1] == {"dataset_id": dataset, "row_count": 10, "version": 1}
    assert events[2][1] == {"dataset_id": dataset, "version": 1}
    assert events[3][1] == {"dataset_id": dataset, "row_count": 30, "version": 3}
    assert events[4][1] == {}
    async with world.database.transaction() as connection:
        rows = (
            await connection.execute(
                text("SELECT object_type, object_id, workspace_id, actor_type FROM audit_event")
            )
        ).all()
    assert {(r[0], r[1], r[2], r[3]) for r in rows} == {
        ("dataset", world.dataset_id, world.workspace_id, "system")
    }


# --- Acceptance criterion 6: readers during a switch -------------------------------------


@pytest.mark.req("FR-PREP-063")
async def test_parallel_readers_see_one_whole_version_while_versions_switch(world: World) -> None:
    sizes = {n: 1000 * n for n in range(1, 7)}
    await world.build(100_000, sizes[1])
    done = asyncio.Event()
    observed: list[list[int]] = [[] for _ in range(6)]

    async def reader(index: int) -> None:
        while not done.is_set():
            source = await world.store.open(world.dataset_id)
            assert source is not None
            ids = await world.ids(source)
            # Version n holds exactly the ids n * 100_000 ... + 1000 * n: whole, never mixed.
            assert ids == list(
                range(source.version * 100_000, source.version * 100_000 + sizes[source.version])
            )
            observed[index].append(source.version)

    async def writer() -> None:
        for number in range(2, 7):
            await world.build(number * 100_000, sizes[number])
        done.set()

    readers = [asyncio.create_task(reader(i)) for i in range(6)]
    await asyncio.wait_for(asyncio.gather(writer(), *readers), 300)
    versions_seen = {v for per_reader in observed for v in per_reader}
    assert len(versions_seen) >= 2
    for per_reader in observed:
        assert per_reader == sorted(per_reader)  # a reader never goes back to an older version
    final = await world.store.open(world.dataset_id)
    assert final is not None
    assert final.version == 6


@pytest.mark.req("FR-PREP-067")
async def test_an_unpin_is_audited_and_a_pin_is_refused_on_nothing(world: World) -> None:
    await world.build(0, 10)
    await world.registry.pin(world.dataset_id, 1)
    await world.registry.unpin(world.dataset_id, 1)
    events = await world.audit()
    assert [event for event, _ in events] == [
        "data.written",
        "dataset.version_pinned",
        "dataset.version_unpinned",
    ]
    assert events[2][1] == {"dataset_id": str(world.dataset_id), "version": 1}
