# SPDX-License-Identifier: AGPL-3.0-or-later
"""File storage interface of ADR-0016 and its local-volume implementation.

Callers name files by key, a relative path of the layout of data-model.md, "File storage layout"
(see `datalab_common.layout`). They never see a file-system path, so that R2 can replace the
implementation with object storage.

Files are immutable. A write goes to a temporary file outside the key space, is flushed to disk,
and only then appears under its key; a second write to an existing key is refused. A process
that stops between the two steps leaves only the temporary file, which the next start removes.
"""

import asyncio
import contextlib
import os
import re
import secrets
from collections.abc import AsyncIterable, AsyncIterator, Callable
from pathlib import Path
from typing import Final, Protocol

from datalab_common.errors import InternalError

TOP_LEVEL: Final = frozenset(
    {"extracts", "uploads", "models", "artifacts", "outputs", "exports", "logs", "cache"}
)
SEGMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,199}$")
MAX_KEY_LENGTH: Final = 1024
CHUNK_BYTES: Final = 1024 * 1024
INCOMING: Final = ".incoming"
FILE_MODE: Final = 0o640
DIRECTORY_MODE: Final = 0o750


class StorageError(InternalError):
    """A storage operation failed. Its message holds the key, never a file-system path."""


class InvalidKeyError(StorageError, ValueError):
    pass


class ObjectExistsError(StorageError):
    pass


class ObjectNotFoundError(StorageError):
    pass


def check_key(key: str, *, prefix: bool = False) -> list[str]:
    """Split a key into segments, refusing anything outside the layout. With `prefix`, a key
    may stop at any depth (it names a folder for `list`)."""
    if len(key) > MAX_KEY_LENGTH:
        raise InvalidKeyError("a storage key is at most 1024 characters")
    segments = key.split("/")
    if segments[0] not in TOP_LEVEL:
        raise InvalidKeyError(f"a storage key starts with one of {', '.join(sorted(TOP_LEVEL))}")
    if not prefix and len(segments) < 2:
        raise InvalidKeyError("a storage key names a file inside a top-level folder")
    for segment in segments[1:]:
        # A segment starts with a letter or digit, so '.', '..' and hidden names are refused.
        if not SEGMENT.match(segment):
            raise InvalidKeyError("a key segment is letters, digits, '.', '_' and '-'")
    return segments


class Storage(Protocol):
    async def put(self, key: str, chunks: AsyncIterable[bytes]) -> int:
        """Store a new file and return its size. Refuses an existing key (ObjectExistsError)."""
        ...

    def get(self, key: str) -> AsyncIterator[bytes]:
        """Stream a file's bytes. ObjectNotFoundError when it does not exist."""
        ...

    async def exists(self, key: str) -> bool: ...

    async def list(self, prefix: str) -> list[str]:
        """Keys of the files under a prefix, sorted."""
        ...

    async def delete(self, key: str) -> None:
        """Remove a file. ObjectNotFoundError when it does not exist."""
        ...

    async def link(self, source: str, target: str) -> None:
        """Make an existing file also available under a new key, without copying it."""
        ...


class LocalStorage:
    """Storage on a mounted directory. The temporary folder is inside the same directory, so
    that publishing a file is a hard link on one file system: atomic, and refused by the
    system when the name exists."""

    def __init__(self, root: Path, *, before_publish: Callable[[], None] | None = None) -> None:
        # `before_publish` runs between the write and the publication; tests use it to stop the
        # process at the worst moment.
        self._root = root
        self._incoming = root / INCOMING
        self._before_publish = before_publish
        self._incoming.mkdir(mode=DIRECTORY_MODE, parents=True, exist_ok=True)
        self.remove_abandoned_writes()

    def remove_abandoned_writes(self) -> int:
        removed = 0
        for leftover in self._incoming.iterdir():
            leftover.unlink(missing_ok=True)
            removed += 1
        return removed

    def ready(self) -> bool:
        """The volume is mounted and writable (readiness check)."""
        return self._incoming.is_dir() and os.access(self._incoming, os.W_OK | os.X_OK)

    def _path(self, key: str, *, prefix: bool = False) -> Path:
        return self._root.joinpath(*check_key(key, prefix=prefix))

    async def put(self, key: str, chunks: AsyncIterable[bytes]) -> int:
        final = self._path(key)
        if await asyncio.to_thread(os.path.lexists, final):
            raise ObjectExistsError(f"'{key}' already exists")
        temporary = self._incoming / secrets.token_hex(16)
        descriptor = await asyncio.to_thread(
            os.open, temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, FILE_MODE
        )
        size = 0
        try:
            with os.fdopen(descriptor, "wb") as file:
                async for chunk in chunks:
                    await asyncio.to_thread(file.write, chunk)
                    size += len(chunk)
                await asyncio.to_thread(file.flush)
                await asyncio.to_thread(os.fsync, file.fileno())
            if self._before_publish is not None:
                self._before_publish()
            await asyncio.to_thread(self._publish, temporary, final, key)
        finally:
            await asyncio.to_thread(temporary.unlink, True)
        return size

    def _publish(self, temporary: Path, final: Path, key: str) -> None:
        for attempt in range(3):
            final.parent.mkdir(mode=DIRECTORY_MODE, parents=True, exist_ok=True)
            try:
                os.link(temporary, final)
                break
            except FileExistsError:
                raise ObjectExistsError(f"'{key}' already exists") from None
            except FileNotFoundError:
                # A deletion removed the emptied folder between mkdir and link; make it again.
                if attempt == 2:
                    raise
        directory = os.open(final.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)

    async def get(self, key: str) -> AsyncIterator[bytes]:
        path = self._path(key)
        try:
            file = await asyncio.to_thread(path.open, "rb")
        except FileNotFoundError, IsADirectoryError, NotADirectoryError:
            raise ObjectNotFoundError(f"'{key}' does not exist") from None
        with file:
            while chunk := await asyncio.to_thread(file.read, CHUNK_BYTES):
                yield chunk

    async def exists(self, key: str) -> bool:
        return await asyncio.to_thread(self._path(key).is_file)

    async def list(self, prefix: str) -> list[str]:
        base = self._path(prefix, prefix=True)

        def walk() -> list[str]:
            if not base.is_dir():
                return []
            return sorted(
                path.relative_to(self._root).as_posix()
                for path in base.rglob("*")
                if path.is_file() and not path.is_symlink()
            )

        return await asyncio.to_thread(walk)

    async def delete(self, key: str) -> None:
        path = self._path(key)

        def remove() -> None:
            try:
                path.unlink()
            except FileNotFoundError, IsADirectoryError, NotADirectoryError:
                raise ObjectNotFoundError(f"'{key}' does not exist") from None
            # Empty folders left behind are removed, up to the top-level folder.
            parent = path.parent
            while parent.parent != self._root:
                with contextlib.suppress(OSError):
                    parent.rmdir()
                parent = parent.parent

        await asyncio.to_thread(remove)

    async def link(self, source: str, target: str) -> None:
        source_path, target_path = self._path(source), self._path(target)

        def make() -> None:
            if not source_path.is_file():
                raise ObjectNotFoundError(f"'{source}' does not exist")
            target_path.parent.mkdir(mode=DIRECTORY_MODE, parents=True, exist_ok=True)
            try:
                os.link(source_path, target_path)
            except FileExistsError:
                raise ObjectExistsError(f"'{target}' already exists") from None

        await asyncio.to_thread(make)
