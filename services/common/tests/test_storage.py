# SPDX-License-Identifier: AGPL-3.0-or-later
"""Storage interface of ADR-0016 on a local volume (WP-M1-03, acceptance criterion 6)."""

import asyncio
import fcntl
import os
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path

import pytest
from datalab_common import layout
from datalab_common.storage import (
    INCOMING,
    InvalidKeyError,
    LocalStorage,
    ObjectExistsError,
    ObjectNotFoundError,
    StorageError,
    check_key,
)

pytestmark = pytest.mark.anyio
KEY = "extracts/d1/1/part-0.parquet"


async def chunks(*parts: bytes) -> AsyncIterator[bytes]:
    for part in parts:
        yield part


async def read(storage: LocalStorage, key: str) -> bytes:
    return b"".join([chunk async for chunk in storage.get(key)])


def temporary_files(root: Path) -> list[Path]:
    """Files being written: inside the temporary folders, lock files excluded."""
    return [
        path
        for path in (root / INCOMING).rglob("*")
        if path.is_file() and path.parent != root / INCOMING
    ]


def visible_files(root: Path) -> list[str]:
    return sorted(
        path.relative_to(root).as_posix()
        for path in root.rglob("*")
        if path.is_file() and INCOMING not in path.parts
    )


async def test_a_file_written_is_read_back_in_chunks(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)
    assert await storage.put(KEY, chunks(b"abc", b"def")) == 6
    assert await read(storage, KEY) == b"abcdef"
    assert await storage.exists(KEY)


async def test_a_large_file_is_streamed_in_bounded_chunks(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)
    await storage.put(KEY, chunks(b"x" * (3 * 1024 * 1024 + 1)))
    sizes = [len(chunk) async for chunk in storage.get(KEY)]
    assert sizes == [1024 * 1024] * 3 + [1]


async def test_a_second_write_to_an_existing_key_is_refused(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)
    await storage.put(KEY, chunks(b"first"))
    with pytest.raises(ObjectExistsError):
        await storage.put(KEY, chunks(b"second"))
    assert await read(storage, KEY) == b"first"
    assert not temporary_files(tmp_path)


async def test_two_concurrent_writes_to_one_key_store_exactly_one(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)
    results = await asyncio.gather(
        storage.put(KEY, chunks(b"a" * 1000)),
        storage.put(KEY, chunks(b"b" * 1000)),
        return_exceptions=True,
    )
    assert sorted(type(result).__name__ for result in results) == ["ObjectExistsError", "int"]
    assert await read(storage, KEY) in {b"a" * 1000, b"b" * 1000}


async def test_a_file_being_written_is_not_visible_under_its_name(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)
    seen_during_write: list[list[str]] = []

    async def observed() -> AsyncIterator[bytes]:
        yield b"part one"
        seen_during_write.append(visible_files(tmp_path))
        assert not await storage.exists(KEY)
        yield b"part two"

    await storage.put(KEY, observed())
    assert seen_during_write == [[]]
    assert visible_files(tmp_path) == [KEY]


async def test_a_crash_between_write_and_rename_leaves_nothing_under_the_name(
    tmp_path: Path,
) -> None:
    class Crash(BaseException):
        """Stands for the process being killed."""

    def crash() -> None:
        # A killed process runs no clean-up, so the temporary file is copied aside first and
        # put back afterwards, as a kill would have left it.
        (leftover,) = temporary_files(tmp_path)
        os.link(leftover, tmp_path / "survivor")
        raise Crash

    storage = LocalStorage(tmp_path, before_publish=crash)
    with pytest.raises(Crash):
        await storage.put(KEY, chunks(b"complete data"))
    os.replace(tmp_path / "survivor", storage._own / "abandoned")
    assert visible_files(tmp_path) == []
    os.close(storage._lock)  # the process ends: its lock is released, its folder stays

    restarted = LocalStorage(tmp_path)
    assert temporary_files(tmp_path) == []
    assert not storage._own.exists()
    assert not await restarted.exists(KEY)
    assert await restarted.put(KEY, chunks(b"again")) == 5


async def test_starting_an_instance_keeps_the_writes_of_live_instances(tmp_path: Path) -> None:
    writer = LocalStorage(tmp_path)
    started: list[LocalStorage] = []

    async def slow() -> AsyncIterator[bytes]:
        yield b"first half "
        started.append(LocalStorage(tmp_path))  # another service starts meanwhile
        yield b"second half"

    assert await writer.put(KEY, slow()) == 22
    assert await read(started[0], KEY) == b"first half second half"


async def test_a_closed_instance_leaves_no_temporary_folder(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)
    storage.close()
    storage.close()
    assert list((tmp_path / INCOMING).iterdir()) == []


async def test_unexpected_entries_in_the_temporary_folder_do_not_stop_a_start(
    tmp_path: Path,
) -> None:
    (tmp_path / INCOMING / "old-folder" / "nested").mkdir(parents=True)
    (tmp_path / INCOMING / "old-file").write_bytes(b"x")
    (tmp_path / INCOMING / "orphan.lock").write_bytes(b"")
    storage = LocalStorage(tmp_path)
    assert sorted(path.name for path in (tmp_path / INCOMING).iterdir()) == sorted(
        [storage._own.name, f"{storage._own.name}.lock"]
    )


async def test_a_failing_source_leaves_no_file(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)

    async def failing() -> AsyncIterator[bytes]:
        yield b"partial"
        raise OSError("source closed")

    with pytest.raises(OSError, match="source closed"):
        await storage.put(KEY, failing())
    assert visible_files(tmp_path) == []
    assert not temporary_files(tmp_path)


async def test_files_are_listed_by_prefix_without_temporary_files(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)
    for key in (KEY, "extracts/d1/1/part-1.parquet", "extracts/d1/2/part-0.parquet", "logs/j1.log"):
        await storage.put(key, chunks(b"x"))
    (storage._own / "pending").write_bytes(b"x")
    assert await storage.list("extracts/d1/1") == [KEY, "extracts/d1/1/part-1.parquet"]
    assert await storage.list("extracts") == [
        KEY,
        "extracts/d1/1/part-1.parquet",
        "extracts/d1/2/part-0.parquet",
    ]
    assert await storage.list("uploads") == []


async def test_a_deleted_file_is_gone_with_its_empty_folders(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)
    await storage.put(KEY, chunks(b"x"))
    await storage.delete(KEY)
    assert not await storage.exists(KEY)
    assert not (tmp_path / "extracts" / "d1").exists()
    assert (tmp_path / "extracts").is_dir()
    with pytest.raises(ObjectNotFoundError):
        await storage.delete(KEY)


async def test_reading_a_missing_file_is_refused(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)
    with pytest.raises(ObjectNotFoundError):
        await read(storage, KEY)
    await storage.put(KEY, chunks(b"x"))
    with pytest.raises(ObjectNotFoundError):
        await read(storage, "extracts/d1/1")


async def test_a_link_shares_a_file_under_a_second_key(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)
    await storage.put(KEY, chunks(b"shared"))
    await storage.link(KEY, "extracts/d1/2/part-0.parquet")
    assert await read(storage, "extracts/d1/2/part-0.parquet") == b"shared"
    with pytest.raises(ObjectExistsError):
        await storage.link(KEY, "extracts/d1/2/part-0.parquet")
    with pytest.raises(ObjectNotFoundError):
        await storage.link("extracts/none/1/part-0.parquet", "extracts/d9/1/part-0.parquet")


@pytest.mark.parametrize(
    "key",
    [
        "",
        "secrets/x",
        "extracts",
        "extracts/../secrets",
        "extracts/./x",
        "extracts/.hidden",
        "/extracts/x",
        "extracts//x",
        "extracts/a b",
        "extracts/" + "a" * 1100,
        ".incoming/x",
    ],
)
async def test_keys_outside_the_layout_are_refused(tmp_path: Path, key: str) -> None:
    storage = LocalStorage(tmp_path)
    with pytest.raises(InvalidKeyError):
        await storage.put(key, chunks(b"x"))


def test_a_prefix_may_name_a_top_level_folder() -> None:
    assert check_key("extracts", prefix=True) == ["extracts"]


async def test_readiness_follows_the_volume(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)
    assert storage.ready()
    storage._own.rmdir()
    assert not storage.ready()


def test_the_layout_builds_the_keys_of_the_data_model() -> None:
    assert layout.extract_part("d1", 3, 0) == "extracts/d1/3/part-0.parquet"
    assert layout.extract_version("d1", 3) == "extracts/d1/3"
    assert layout.upload_original("w1", "u1") == "uploads/w1/u1/original"
    assert layout.upload_parsed("w1", "u1") == "uploads/w1/u1/parsed.parquet"
    assert layout.model_file("r1", "model.onnx") == "models/r1/model/model.onnx"
    assert layout.checkpoint_file("r1", 4, "state.bin") == "models/r1/checkpoints/4/state.bin"
    assert layout.artifact("r1", "plot.png") == "artifacts/r1/plot.png"
    assert layout.notebook_output("n1", "o1") == "outputs/n1/o1"
    assert layout.export_file("j1", "sales.csv") == "exports/j1/sales.csv"
    assert layout.job_log("j1") == "logs/j1.log"
    assert layout.cached_result("ab12") == "cache/results/ab12.arrow"


def test_the_layout_refuses_identifiers_that_escape_it() -> None:
    with pytest.raises(InvalidKeyError):
        layout.artifact("r1", "../../secrets")
    with pytest.raises(InvalidKeyError):
        layout.extract_version("..", 1)


async def test_publishing_retries_when_a_deletion_removed_the_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    storage = LocalStorage(tmp_path)
    real_link = os.link
    failures = iter([True])

    def racing_link(source: Path, target: Path, **options: bool) -> None:
        if next(failures, False):
            raise FileNotFoundError
        real_link(source, target, **options)

    monkeypatch.setattr(os, "link", racing_link)
    assert await storage.put(KEY, chunks(b"x")) == 1


async def test_publishing_gives_up_after_three_attempts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    storage = LocalStorage(tmp_path)

    def missing(source: Path, target: Path, **options: bool) -> None:
        raise FileNotFoundError

    monkeypatch.setattr(os, "link", missing)
    with pytest.raises(StorageError, match="could not be published"):
        await storage.put(KEY, chunks(b"x"))
    assert not temporary_files(tmp_path)


@pytest.mark.parametrize("operation", ["get", "exists", "put", "delete", "list", "link"])
async def test_a_key_through_a_link_is_refused_by_every_operation(
    tmp_path: Path, operation: str
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_bytes(b"outside")
    root = tmp_path / "root"
    storage = LocalStorage(root)
    (root / "models" / "r1" / "model").mkdir(parents=True)
    (root / "models" / "r1" / "model" / "weights").symlink_to(outside / "secret.txt")
    (root / "exports").symlink_to(outside)
    calls: dict[str, Callable[[], Awaitable[object]]] = {
        "get": lambda: read(storage, "models/r1/model/weights"),
        "exists": lambda: storage.exists("models/r1/model/weights"),
        "put": lambda: storage.put("exports/j1/escaped", chunks(b"x")),
        "delete": lambda: storage.delete("models/r1/model/weights"),
        "list": lambda: storage.list("exports"),
        "link": lambda: storage.link("models/r1/model/weights", "artifacts/r1/copy"),
    }
    with pytest.raises(InvalidKeyError, match="link"):
        await calls[operation]()
    assert sorted(path.name for path in outside.iterdir()) == ["secret.txt"]


async def test_listing_leaves_out_linked_files_below_the_prefix(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path / "root")
    await storage.put(KEY, chunks(b"x"))
    (tmp_path / "root" / "extracts" / "d1" / "1" / "linked").symlink_to(tmp_path)
    assert await storage.list("extracts") == [KEY]


async def test_a_key_whose_folder_is_a_file_is_refused(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)
    await storage.put("logs/j1.log", chunks(b"x"))
    with pytest.raises(InvalidKeyError, match="is a file"):
        await storage.put("logs/j1.log/inner", chunks(b"x"))
    with pytest.raises(ObjectNotFoundError):
        await read(storage, "logs/j1.log/inner")
    assert not await storage.exists("logs/j1.log/inner")


async def test_a_trailing_newline_in_a_key_is_refused() -> None:
    with pytest.raises(InvalidKeyError):
        check_key("extracts/d/1/part\n")


async def test_deleting_a_folder_key_is_refused(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)
    await storage.put(KEY, chunks(b"x"))
    with pytest.raises(ObjectNotFoundError):
        await storage.delete("extracts/d1/1")
    with pytest.raises(ObjectNotFoundError):
        await storage.delete(KEY + "/inner")


async def test_listing_leaves_out_linked_files(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path / "root")
    await storage.put(KEY, chunks(b"x"))
    (tmp_path / "outside.txt").write_bytes(b"x")
    (tmp_path / "root" / "extracts" / "d1" / "1" / "part-9.parquet").symlink_to(
        tmp_path / "outside.txt"
    )
    assert await storage.list("extracts") == [KEY]


def test_a_lock_file_removed_by_a_concurrent_clean_up_is_replaced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_exists = os.path.exists
    vanished = iter([True])

    def racing_exists(path: object) -> bool:
        if str(path).endswith(".lock") and next(vanished, False):
            return False
        return real_exists(path)  # type: ignore[arg-type]  # the paths os.path.exists accepts

    monkeypatch.setattr(os.path, "exists", racing_exists)
    storage = LocalStorage(tmp_path)
    assert storage.ready()


def test_a_lock_file_already_gone_is_skipped(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)
    assert storage._remove_if_unlocked(tmp_path / INCOMING / "gone.lock") == 0


async def test_a_folder_created_concurrently_is_used(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    storage = LocalStorage(tmp_path)
    real_mkdir = Path.mkdir

    def racing_mkdir(self: Path, mode: int = 0o777, *args: bool, **kwargs: bool) -> None:
        real_mkdir(self, mode, *args, **kwargs)
        if self.name == "d1":
            raise FileExistsError(self)

    monkeypatch.setattr(Path, "mkdir", racing_mkdir)
    assert await storage.put(KEY, chunks(b"x")) == 1


def test_a_lock_file_taken_by_a_concurrent_clean_up_is_replaced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_flock = fcntl.flock
    contended = iter([True])

    def racing_flock(descriptor: int, operation: int) -> None:
        # The first claim finds its new lock file already held by another process's clean-up.
        if operation & fcntl.LOCK_NB and next(contended, False):
            raise BlockingIOError
        real_flock(descriptor, operation)

    monkeypatch.setattr(fcntl, "flock", racing_flock)
    storage = LocalStorage(tmp_path)
    assert storage.ready()
    locks = [path for path in (tmp_path / INCOMING).iterdir() if path.name.endswith(".lock")]
    assert len(locks) == 2  # the contended file is left for the clean-up that holds it
