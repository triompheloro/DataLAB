# SPDX-License-Identifier: AGPL-3.0-or-later
"""File storage interface of ADR-0016 and its local-volume implementation.

Callers name files by key, a relative path of the layout of data-model.md, "File storage layout"
(see `datalab_common.layout`). They never see a file-system path, so that R2 can replace the
implementation with object storage.

Files are immutable. A write goes to a temporary file outside the key space, is flushed to disk,
and only then appears under its key; a second write to an existing key is refused. Several
services share the volume: each instance writes in its own temporary folder, held by a lock on
a file next to it. A process that stops between the two steps leaves its folder unlocked, and the
next instance to start removes it; folders of live instances are left alone.

Links inside the volume are refused: a key never resolves through a symbolic link, so every
operation sees the same files. Another disk is mounted at a top-level folder, not linked.
"""

import asyncio
import contextlib
import fcntl
import os
import re
import secrets
import shutil
import stat
from collections.abc import AsyncIterable, AsyncIterator, Callable
from pathlib import Path
from typing import Final, Protocol

from datalab_common.errors import InternalError

TOP_LEVEL: Final = frozenset(
    {"extracts", "uploads", "models", "artifacts", "outputs", "exports", "logs", "cache", "code"}
)
SEGMENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,199}")
MAX_KEY_LENGTH: Final = 1024
CHUNK_BYTES: Final = 1024 * 1024
INCOMING: Final = ".incoming"
LOCK_SUFFIX: Final = ".lock"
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
        if not SEGMENT.fullmatch(segment):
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
    """Storage on a mounted directory. The temporary folders are inside the same directory, so
    that publishing a file is a hard link on one file system: atomic, and refused by the
    system when the name exists."""

    def __init__(self, root: Path, *, before_publish: Callable[[], None] | None = None) -> None:
        # `before_publish` runs between the write and the publication; tests use it to stop the
        # process at the worst moment.
        self._root = root.resolve()
        self._incoming = self._root / INCOMING
        self._before_publish = before_publish
        self._incoming.mkdir(mode=DIRECTORY_MODE, parents=True, exist_ok=True)
        self.remove_abandoned_writes()
        self._lock, self._own = self._claim_folder()

    def _claim_folder(self) -> tuple[int, Path]:
        """Create and lock this instance's temporary folder. The lock file comes first, so a
        folder without a lock file is never in use."""
        while True:
            name = secrets.token_hex(16)
            lock_path = self._incoming / f"{name}{LOCK_SUFFIX}"
            descriptor = os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_EXCL, FILE_MODE)
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                # Another process's clean-up locked the new file first and will remove it.
                os.close(descriptor)
                continue
            # A clean-up running at the same moment may have removed the file between its
            # creation and the lock; the lock then holds nothing and another name is tried.
            if (
                os.path.exists(lock_path)
                and os.stat(lock_path).st_ino == os.fstat(descriptor).st_ino
            ):
                folder = self._incoming / name
                folder.mkdir(mode=DIRECTORY_MODE)
                return descriptor, folder
            os.close(descriptor)

    def close(self) -> None:
        """Release this instance's temporary folder, as the end of the process would."""
        if self._lock >= 0:
            shutil.rmtree(self._own, ignore_errors=True)
            with contextlib.suppress(FileNotFoundError):
                (self._incoming / f"{self._own.name}{LOCK_SUFFIX}").unlink()
            os.close(self._lock)
            self._lock = -1

    def remove_abandoned_writes(self) -> int:
        """Remove the temporary folders whose lock no live instance holds."""
        removed = 0
        for entry in sorted(self._incoming.iterdir()):
            if entry.name.endswith(LOCK_SUFFIX):
                removed += self._remove_if_unlocked(entry)
            elif not (self._incoming / f"{entry.name}{LOCK_SUFFIX}").exists():
                # No lock file: never in use (the lock file is created first) or left over.
                self._remove_entry(entry)
                removed += 1
        return removed

    def _remove_if_unlocked(self, lock_path: Path) -> int:
        try:
            descriptor = os.open(lock_path, os.O_RDWR)
        except FileNotFoundError:
            return 0
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(descriptor)
            return 0
        try:
            self._remove_entry(lock_path.with_name(lock_path.name.removesuffix(LOCK_SUFFIX)))
            lock_path.unlink(missing_ok=True)
        finally:
            os.close(descriptor)
        return 1

    @staticmethod
    def _remove_entry(entry: Path) -> None:
        if entry.is_dir() and not entry.is_symlink():
            shutil.rmtree(entry, ignore_errors=True)
        else:
            entry.unlink(missing_ok=True)

    def ready(self) -> bool:
        """The volume is mounted and writable (readiness check)."""
        return self._own.is_dir() and os.access(self._own, os.W_OK | os.X_OK)

    def _path(self, key: str, *, prefix: bool = False) -> Path:
        return self._root.joinpath(*check_key(key, prefix=prefix))

    def _refuse_links(self, path: Path, key: str) -> None:
        """Refuse a key any of whose existing components is a symbolic link. Runs in a thread."""
        current = self._root
        for part in path.relative_to(self._root).parts:
            current /= part
            try:
                mode = os.lstat(current).st_mode
            except FileNotFoundError, NotADirectoryError:
                return
            if stat.S_ISLNK(mode):
                raise InvalidKeyError(f"'{key}' goes through a link, which storage refuses")

    def _make_folders(self, folder: Path, key: str) -> None:
        """Create the missing folders of a key, each made durable in its parent."""
        missing = []
        current = folder
        while current != self._root and not current.exists():
            missing.append(current)
            current = current.parent
        for created in reversed(missing):
            try:
                created.mkdir(mode=DIRECTORY_MODE)
            except FileExistsError:
                if not created.is_dir() or created.is_symlink():
                    raise InvalidKeyError(f"a part of '{key}' is a file") from None
                continue
            _sync_folder(created.parent)
        if not folder.is_dir() or folder.is_symlink():
            raise InvalidKeyError(f"a part of '{key}' is a file")

    def _link(self, source: Path, target: Path, key: str) -> None:
        """Hard-link `source` at `target`, retrying when a deletion removes an emptied folder
        between the folder's creation and the link."""
        for attempt in range(3):
            self._refuse_links(target, key)
            self._make_folders(target.parent, key)
            try:
                os.link(source, target, follow_symlinks=False)
                break
            except FileExistsError:
                raise ObjectExistsError(f"'{key}' already exists") from None
            except FileNotFoundError:
                if attempt == 2:
                    raise StorageError(f"'{key}' could not be published") from None
        _sync_folder(target.parent)

    def _folder_path(self, prefix: str) -> Path:
        if "/" not in prefix:
            raise InvalidKeyError("a folder is inside a top-level folder, never one itself")
        return self._path(prefix, prefix=True)

    def local_path(self, key: str) -> Path:
        """The file-system path of a key, for the local tools that need one (a Parquet writer, a
        hard link). Refuses a key that goes through a link. Not part of the `Storage` interface:
        object storage has no such path."""
        path = self._path(key, prefix=True)
        self._refuse_links(path, key)
        return path

    def new_staging(self) -> Path:
        """A new empty folder inside this instance's temporary folder, on the volume itself so
        that `publish_folder` is a rename. A process that stops leaves it for the next instance to
        remove, as for a file being written."""
        folder = self._own / secrets.token_hex(16)
        folder.mkdir(mode=DIRECTORY_MODE)
        return folder

    def publish_folder(self, staging: Path, prefix: str) -> None:
        """Make a staging folder appear, whole, under the key prefix `prefix`: one rename, so a
        reader sees the folder complete or not at all. Refuses an existing prefix."""
        target = self._folder_path(prefix)
        if staging.parent != self._own or staging.is_symlink() or not staging.is_dir():
            raise StorageError("only a staging folder of this instance is published")
        self._refuse_links(target, prefix)
        if os.path.lexists(target):
            raise ObjectExistsError(f"'{prefix}' already exists")
        for file in staging.iterdir():
            descriptor = os.open(file, os.O_RDONLY | os.O_NOFOLLOW)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
        _sync_folder(staging)
        self._make_folders(target.parent, prefix)
        try:
            os.rename(staging, target)
        except OSError:
            raise ObjectExistsError(f"'{prefix}' already exists") from None
        _sync_folder(target.parent)

    def delete_folder(self, prefix: str) -> None:
        """Remove a folder and its files. The folder leaves the key space first, in one rename,
        so nobody sees it half removed; a failure after that leaves a temporary folder the next
        instance removes."""
        target = self._folder_path(prefix)
        self._refuse_links(target, prefix)
        if not target.is_dir():
            raise ObjectNotFoundError(f"'{prefix}' does not exist")
        trash = self._own / secrets.token_hex(16)
        os.rename(target, trash)
        _sync_folder(target.parent)
        shutil.rmtree(trash, ignore_errors=True)

    async def put(self, key: str, chunks: AsyncIterable[bytes]) -> int:
        final = self._path(key)
        await asyncio.to_thread(self._refuse_links, final, key)
        if await asyncio.to_thread(os.path.lexists, final):
            raise ObjectExistsError(f"'{key}' already exists")
        temporary = self._own / secrets.token_hex(16)
        descriptor = await asyncio.to_thread(
            os.open, temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, FILE_MODE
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
            await asyncio.to_thread(self._link, temporary, final, key)
        finally:
            await asyncio.to_thread(temporary.unlink, True)
        return size

    async def get(self, key: str) -> AsyncIterator[bytes]:
        path = self._path(key)

        def open_file() -> int:
            self._refuse_links(path, key)
            try:
                descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
            except FileNotFoundError, NotADirectoryError:
                raise ObjectNotFoundError(f"'{key}' does not exist") from None
            if not stat.S_ISREG(os.fstat(descriptor).st_mode):
                os.close(descriptor)
                raise ObjectNotFoundError(f"'{key}' does not exist")
            return descriptor

        descriptor = await asyncio.to_thread(open_file)
        with os.fdopen(descriptor, "rb") as file:
            while chunk := await asyncio.to_thread(file.read, CHUNK_BYTES):
                yield chunk

    async def exists(self, key: str) -> bool:
        path = self._path(key)

        def check() -> bool:
            self._refuse_links(path, key)
            try:
                return stat.S_ISREG(os.lstat(path).st_mode)
            except FileNotFoundError, NotADirectoryError:
                return False

        return await asyncio.to_thread(check)

    async def list(self, prefix: str) -> list[str]:
        base = self._path(prefix, prefix=True)

        def walk() -> list[str]:
            self._refuse_links(base, prefix)
            if not base.is_dir():
                return []
            found = []
            # os.walk does not descend into linked folders; linked files are left out, as every
            # other operation refuses them.
            for folder, _, names in os.walk(base):
                for name in names:
                    path = Path(folder) / name
                    if stat.S_ISREG(os.lstat(path).st_mode):
                        found.append(path.relative_to(self._root).as_posix())
            return sorted(found)

        return await asyncio.to_thread(walk)

    async def delete(self, key: str) -> None:
        path = self._path(key)

        def remove() -> None:
            self._refuse_links(path, key)
            try:
                if not stat.S_ISREG(os.lstat(path).st_mode):
                    raise ObjectNotFoundError(f"'{key}' does not exist")
                path.unlink()
            except FileNotFoundError, NotADirectoryError:
                raise ObjectNotFoundError(f"'{key}' does not exist") from None
            _sync_folder(path.parent)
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
            self._refuse_links(source_path, source)
            try:
                regular = stat.S_ISREG(os.lstat(source_path).st_mode)
            except FileNotFoundError, NotADirectoryError:
                regular = False
            if not regular:
                raise ObjectNotFoundError(f"'{source}' does not exist")
            self._link(source_path, target_path, target)

        await asyncio.to_thread(make)


def _sync_folder(folder: Path) -> None:
    descriptor = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
