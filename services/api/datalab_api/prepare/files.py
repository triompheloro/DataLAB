# SPDX-License-Identifier: AGPL-3.0-or-later
"""The files of an upload in the file storage, and what is done to them without ever parsing them
(NFR-SEC-009): parts received, joined into the raw file, the folders a parser sandbox is given, and
the Parquet file it writes, which is only checked for its size and its first and last four bytes.

This module never opens a raw or parsed file with a parser: no Parquet, Excel, CSV or JSON library
is imported by the API service for a user's file.
"""

import asyncio
import contextlib
import math
import os
import stat
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Final

from datalab_common import layout
from datalab_common.errors import (
    ConflictError,
    FieldProblem,
    PayloadTooLargeError,
    ValidationFailedError,
)
from datalab_common.storage import LocalStorage, ObjectExistsError, ObjectNotFoundError

# Parts are at least this large; a larger file has larger parts, so that none has more than
# MAX_PARTS.
PART_BYTES: Final = 16 * 1024 * 1024
MAX_PARTS: Final = 10_000
# The most the parser may write (the parser's own limit and the sandbox's file size limit).
MAX_PARSED_BYTES: Final = (2048 + 64) * 1024 * 1024
MAGIC: Final = b"PAR1"
ORIGINAL: Final = "original"
PARSED: Final = "parsed.parquet"
REPORT: Final = "report.json"


def part_size(size_bytes: int) -> int:
    return max(PART_BYTES, math.ceil(size_bytes / MAX_PARTS))


def part_count(size_bytes: int, part_bytes: int) -> int:
    return math.ceil(size_bytes / part_bytes)


def expected_part(size_bytes: int, part_bytes: int, number: int) -> int:
    """The bytes of part `number`: a whole part, or what is left for the last one."""
    return min(part_bytes, size_bytes - (number - 1) * part_bytes)


def _problem(path: str, code: str) -> FieldProblem:
    return FieldProblem(path=path, code=code, message_key=code)


async def receive_part(
    storage: LocalStorage,
    workspace_id: uuid.UUID,
    upload_id: uuid.UUID,
    number: int,
    chunks: AsyncIterator[bytes],
    expected: int,
) -> None:
    """Store a part, replacing one sent before (a retry). Exactly `expected` bytes, or nothing."""
    key = layout.upload_part(workspace_id, upload_id, number)
    received = 0

    async def counted() -> AsyncIterator[bytes]:
        nonlocal received
        async for chunk in chunks:
            received += len(chunk)
            if received > expected:
                raise PayloadTooLargeError()
            yield chunk

    with contextlib.suppress(ObjectNotFoundError):
        await storage.delete(key)
    try:
        await storage.put(key, counted())
    except ObjectExistsError:
        raise ConflictError() from None
    if received != expected:
        await storage.delete(key)
        raise ValidationFailedError(problems=(_problem(f"/parts/{number}", "wrong_part_size"),))


async def missing_parts(
    storage: LocalStorage,
    workspace_id: uuid.UUID,
    upload_id: uuid.UUID,
    size_bytes: int,
    part_bytes: int,
) -> list[int]:
    """The numbers of the parts that are not there, or not the size they must be."""
    missing: list[int] = []
    for number in range(1, part_count(size_bytes, part_bytes) + 1):
        key = layout.upload_part(workspace_id, upload_id, number)
        found = await asyncio.to_thread(_size_of, storage, key)
        if found != expected_part(size_bytes, part_bytes, number):
            missing.append(number)
    return missing


def _size_of(storage: LocalStorage, key: str) -> int | None:
    try:
        return storage.local_path(key).stat().st_size
    except OSError:
        return None


async def join_parts(
    storage: LocalStorage,
    workspace_id: uuid.UUID,
    upload_id: uuid.UUID,
    size_bytes: int,
    part_bytes: int,
) -> None:
    """The parts, in order, as the raw file; then the parts are removed. A raw file of another
    size than declared is removed and refused."""
    original = layout.upload_original(workspace_id, upload_id)
    numbers = range(1, part_count(size_bytes, part_bytes) + 1)

    async def whole() -> AsyncIterator[bytes]:
        for number in numbers:
            async for chunk in storage.get(layout.upload_part(workspace_id, upload_id, number)):
                yield chunk

    if not await storage.exists(original):
        try:
            stored = await storage.put(original, whole())
        except ObjectNotFoundError:
            # A part was removed while the file was being joined.
            raise ValidationFailedError(problems=(_problem("/parts", "missing_part"),)) from None
        if stored != size_bytes:
            await storage.delete(original)
            raise ValidationFailedError(problems=(_problem("/size_bytes", "size_mismatch"),))
    for number in numbers:
        try:
            await storage.delete(layout.upload_part(workspace_id, upload_id, number))
        except ObjectNotFoundError:
            continue


def prepare_run(
    storage: LocalStorage, workspace_id: uuid.UUID, upload_id: uuid.UUID, sandbox_id: str
) -> None:
    """The two folders of a parse: `in`, holding the raw file (the same file, linked, never a
    copy) for the sandbox to read, and `out`, empty, for what it writes."""
    original = storage.local_path(layout.upload_original(workspace_id, upload_id))
    staging = storage.new_staging()
    os.link(original, staging / ORIGINAL, follow_symlinks=False)
    storage.publish_folder(staging, layout.upload_run(workspace_id, upload_id, "in", sandbox_id))
    storage.publish_folder(
        storage.new_staging(), layout.upload_run(workspace_id, upload_id, "out", sandbox_id)
    )


def finish_run(
    storage: LocalStorage, workspace_id: uuid.UUID, upload_id: uuid.UUID, sandbox_id: str
) -> None:
    """Remove both folders of a parse, whatever happened."""
    for role in ("in", "out"):
        try:
            storage.delete_folder(layout.upload_run(workspace_id, upload_id, role, sandbox_id))
        except ObjectNotFoundError:
            continue


def output_path(
    storage: LocalStorage,
    workspace_id: uuid.UUID,
    upload_id: uuid.UUID,
    sandbox_id: str,
    name: str,
) -> Path | None:
    """The path of a file the sandbox wrote, when it is a regular file in its output folder."""
    folder = layout.upload_run(workspace_id, upload_id, "out", sandbox_id)
    try:
        path = storage.local_path(f"{folder}/{name}")
        mode = path.lstat().st_mode
    except OSError, ValueError:
        return None
    return path if stat.S_ISREG(mode) else None


def looks_like_parquet(path: Path) -> int | None:
    """The size of a file that is a plausible Parquet file: a regular file of at most the limit
    that begins and ends with `PAR1`. This does not read the file as Parquet; the query service
    does, and a file that only looks right is refused there."""
    try:
        size = path.stat().st_size
        if not 8 <= size <= MAX_PARSED_BYTES:
            return None
        with path.open("rb") as handle:
            head = handle.read(4)
            handle.seek(-4, os.SEEK_END)
            tail = handle.read(4)
    except OSError:
        return None
    return size if head == MAGIC and tail == MAGIC else None


async def publish_parsed(
    storage: LocalStorage,
    workspace_id: uuid.UUID,
    upload_id: uuid.UUID,
    sandbox_id: str,
) -> None:
    """Make the sandbox's Parquet file the upload's parsed file, in place of an earlier one."""
    source = layout.upload_run(workspace_id, upload_id, "out", sandbox_id) + "/" + PARSED
    target = layout.upload_parsed(workspace_id, upload_id)
    if await storage.exists(target):
        await storage.delete(target)
    await storage.link(source, target)
