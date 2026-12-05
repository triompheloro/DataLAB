# SPDX-License-Identifier: AGPL-3.0-or-later
"""The extract store: immutable Parquet versions, atomic switch, incremental build, retention
(query-engine.md, "Extracts"; FR-PREP-063, -065, -067).

A build writes into a staging folder of the storage layer, computes the statistics from what it
wrote, then asks the registry to switch: under the dataset's lock the registry gives the next
number, the store renames the staging folder to `extracts/<dataset>/<number>/` (one rename), and
one metadata transaction records the version and makes it current. Until that transaction
commits, no reader can name the new folder; a build that fails or a process killed before that
leaves the previous version current. Between the rename and the commit a killed process leaves a
folder no version names: `sweep` removes it, and so does the next build to take that number.

The registry is the metadata side, held by the API service's catalogue (`ExtractVersions`); this
module knows it only through `VersionRegistry`.
"""

import asyncio
import contextlib
import shutil
import uuid
from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import duckdb
import pyarrow as pa  # type: ignore[import-untyped]  # pyarrow ships no type stubs
import pyarrow.parquet as pq  # type: ignore[import-untyped]  # pyarrow ships no type stubs
from datalab_common import layout
from datalab_common.errors import NotFoundError, ValidationFailedError
from datalab_common.storage import LocalStorage, ObjectNotFoundError

from datalab_query.extracts import statistics, writer
from datalab_query.planner.plan import ExtractSource


@dataclass(frozen=True)
class NewVersion:
    """What the registry records for a version."""

    row_count: int
    size: int
    schema: list[dict[str, str]]
    statistics: dict[str, Any]


class VersionRegistry(Protocol):
    async def current(self, dataset_id: uuid.UUID) -> int | None:
        """The number of the current version; none before the first build."""
        ...

    async def switch(
        self,
        dataset_id: uuid.UUID,
        version: NewVersion,
        *,
        expected: int | None,
        publish: Callable[[int], Awaitable[str]],
    ) -> int:
        """Under the dataset's lock: refuse (ConflictError) when the current version is not
        `expected`; take the next number; call `publish(number)`, which puts the folder in place
        and returns its key prefix; record the version, make it current and audit it in one
        transaction. Returns the number. A failure anywhere records nothing."""
        ...

    async def release(self, dataset_id: uuid.UUID, *, everything: bool) -> list[int]:
        """Remove the records of the versions that are neither current nor pinned and are expired
        (all of them with `everything`), audited in the same transaction. Returns their numbers."""
        ...

    async def sweep(
        self,
        dataset_id: uuid.UUID,
        present: Sequence[int],
        remove: Callable[[int], Awaitable[None]],
    ) -> int:
        """Under the dataset's lock, call `remove` for each number of `present` no version
        names. Returns how many."""
        ...


@dataclass(frozen=True)
class Built:
    number: int
    row_count: int


class ExtractStore:
    def __init__(
        self,
        storage: LocalStorage,
        registry: VersionRegistry,
        *,
        row_group_rows: int = writer.ROW_GROUP_ROWS,
        rows_per_file: int = writer.ROWS_PER_FILE,
    ) -> None:
        if row_group_rows < 1 or rows_per_file < row_group_rows:
            raise ValueError("a file holds at least one row group")
        self._storage = storage
        self._registry = registry
        self._row_group_rows = row_group_rows
        self._rows_per_file = rows_per_file

    async def build_from_batches(
        self,
        dataset_id: uuid.UUID,
        schema: pa.Schema,
        batches: Iterable[pa.RecordBatch],
        *,
        keep: Sequence[int] = (),
    ) -> Built:
        """Build a version from an Arrow stream. With `keep`, the version also holds the listed
        parts of the current one, hard-linked (an incremental build): the stream is only the new
        rows, and its schema must be that of the kept files."""

        def write(staging: Path, first: int) -> None:
            writer.write_batches(
                staging,
                schema,
                batches,
                first=first,
                row_group_rows=self._row_group_rows,
                rows_per_file=self._rows_per_file,
            )

        return await self._build(dataset_id, keep, write)

    async def build_from_plan(
        self,
        dataset_id: uuid.UUID,
        engine: duckdb.DuckDBPyConnection,
        sql: str,
        *,
        keep: Sequence[int] = (),
    ) -> Built:
        """Build a version from a plan's SQL, written with DuckDB's `COPY … TO` as one new part."""

        def write(staging: Path, first: int) -> None:
            writer.copy_plan(
                engine, sql, staging, number=first, row_group_rows=self._row_group_rows
            )

        return await self._build(dataset_id, keep, write)

    async def _build(
        self,
        dataset_id: uuid.UUID,
        keep: Sequence[int],
        write: Callable[[Path, int], None],
    ) -> Built:
        expected = await self._registry.current(dataset_id)
        if keep and expected is None:
            raise ValidationFailedError("there is no previous version to keep files from")
        if len(set(keep)) != len(keep):
            raise ValidationFailedError("a part is kept once")
        base = None
        if expected is not None:
            base = self._storage.local_path(layout.extract_version(dataset_id, expected))
        staging = await asyncio.to_thread(self._storage.new_staging)
        try:
            version = await asyncio.to_thread(self._stage, staging, base, keep, write)
            published: list[int] = []

            async def publish(number: int) -> str:
                prefix = layout.extract_version(dataset_id, number)
                # Under the dataset's lock the number is unnamed: a folder here is the leftover
                # of a build that stopped after its rename.
                if await asyncio.to_thread(self._exists, prefix):
                    await asyncio.to_thread(self._storage.delete_folder, prefix)
                await asyncio.to_thread(self._storage.publish_folder, staging, prefix)
                published.append(number)
                return prefix

            try:
                number = await self._registry.switch(
                    dataset_id, version, expected=expected, publish=publish
                )
            except BaseException:
                # A folder may be in place without a record. The registry says which are
                # unnamed, so a committed version is never touched.
                if published:
                    with contextlib.suppress(Exception):
                        await self.sweep(dataset_id)
                raise
        finally:
            await asyncio.to_thread(shutil.rmtree, staging, True)
        return Built(number, version.row_count)

    @staticmethod
    def _stage(
        staging: Path,
        base: Path | None,
        keep: Sequence[int],
        write: Callable[[Path, int], None],
    ) -> NewVersion:
        """Write the new files next to the hard links of the kept ones, then measure the whole."""
        if keep and base is not None:
            writer.link_parts(base, staging, keep)
        write(staging, max(keep, default=-1) + 1)
        files = sorted(staging.iterdir())
        if keep:
            # The new rows must have exactly the columns and types of the kept files: a plan's
            # result is checked as a stream is, after it is written.
            reference = pq.read_schema(staging / writer.part_name(keep[0]))
            for file in files:
                if not pq.read_schema(file).equals(reference):
                    raise ValidationFailedError("new rows do not have the schema of the kept files")
        with duckdb.connect(":memory:") as engine:
            columns, found = statistics.compute(engine, [str(file) for file in files])
        return NewVersion(
            found["row_count"], sum(file.stat().st_size for file in files), columns, found
        )

    def _exists(self, prefix: str) -> bool:
        return self._storage.local_path(prefix).is_dir()

    async def open(self, dataset_id: uuid.UUID) -> ExtractSource | None:
        """The current version as a scan source. The source names one immutable version: a reader
        that holds it keeps reading that version whatever switches after."""
        number = await self._registry.current(dataset_id)
        if number is None:
            return None
        return await self.source(dataset_id, number)

    async def source(self, dataset_id: uuid.UUID, number: int) -> ExtractSource:
        prefix = layout.extract_version(dataset_id, number)
        files = [key for key in await self._storage.list(prefix) if key.endswith(".parquet")]
        if not files:
            raise NotFoundError("the version has no files")
        return ExtractSource(dataset_id=dataset_id, version=number, files=tuple(files))

    async def parts(self, dataset_id: uuid.UUID) -> list[int]:
        """The part numbers of the current version: what an incremental build may keep."""
        source = await self.open(dataset_id)
        if source is None:
            return []
        found = (writer.part_number(Path(key).name) for key in source.files)
        return sorted(number for number in found if number is not None)

    async def remove_expired(self, dataset_id: uuid.UUID) -> list[int]:
        """Retention: remove the versions whose period is over, unless current or pinned."""
        return await self._release(dataset_id, everything=False)

    async def purge(self, dataset_id: uuid.UUID) -> list[int]:
        """Purge (FR-WS-088): remove every version that is not current and not pinned, expired
        or not, and the folders no version names."""
        removed = await self._release(dataset_id, everything=True)
        await self.sweep(dataset_id)
        return removed

    async def _release(self, dataset_id: uuid.UUID, *, everything: bool) -> list[int]:
        # The records go first and commit; a failure while deleting files leaves folders no
        # version names, which `sweep` removes, never a record whose files are gone.
        removed = await self._registry.release(dataset_id, everything=everything)
        for number in removed:
            await self._remove(dataset_id, number)
        return removed

    async def _remove(self, dataset_id: uuid.UUID, number: int) -> None:
        prefix = layout.extract_version(dataset_id, number)
        if await asyncio.to_thread(self._exists, prefix):
            # Already gone (a removal that ran twice) is a success.
            with contextlib.suppress(ObjectNotFoundError):
                await asyncio.to_thread(self._storage.delete_folder, prefix)

    async def sweep(self, dataset_id: uuid.UUID) -> int:
        """Remove the version folders no version names: what a killed build or a failed removal
        left."""
        keys = await self._storage.list(f"extracts/{dataset_id}")
        present = sorted(
            {
                int(key.split("/")[2])
                for key in keys
                if key.split("/")[2].isdecimal() and key.split("/")[2].isascii()
            }
        )
        return await self._registry.sweep(
            dataset_id, present, lambda number: self._remove(dataset_id, number)
        )
