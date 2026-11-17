# SPDX-License-Identifier: AGPL-3.0-or-later
"""Storage interface of ADR-0016 on a local volume (WP-M1-03, acceptance criterion 6)."""

import asyncio
import os
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from datalab_common import layout
from datalab_common.storage import (
    INCOMING,
    InvalidKeyError,
    LocalStorage,
    ObjectExistsError,
    ObjectNotFoundError,
    check_key,
)

pytestmark = pytest.mark.anyio
KEY = "extracts/d1/1/part-0.parquet"


async def chunks(*parts: bytes) -> AsyncIterator[bytes]:
    for part in parts:
        yield part


async def read(storage: LocalStorage, key: str) -> bytes:
    return b"".join([chunk async for chunk in storage.get(key)])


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
    assert not list((tmp_path / INCOMING).iterdir())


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
        for leftover in (tmp_path / INCOMING).iterdir():
            os.link(leftover, tmp_path / "survivor")
        raise Crash

    storage = LocalStorage(tmp_path, before_publish=crash)
    with pytest.raises(Crash):
        await storage.put(KEY, chunks(b"complete data"))
    os.replace(tmp_path / "survivor", tmp_path / INCOMING / "abandoned")
    assert visible_files(tmp_path) == []

    restarted = LocalStorage(tmp_path)
    assert not list((tmp_path / INCOMING).iterdir())
    assert not await restarted.exists(KEY)
    assert await restarted.put(KEY, chunks(b"again")) == 5


async def test_a_failing_source_leaves_no_file(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)

    async def failing() -> AsyncIterator[bytes]:
        yield b"partial"
        raise OSError("source closed")

    with pytest.raises(OSError, match="source closed"):
        await storage.put(KEY, failing())
    assert visible_files(tmp_path) == []
    assert not list((tmp_path / INCOMING).iterdir())


async def test_files_are_listed_by_prefix_without_temporary_files(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)
    for key in (KEY, "extracts/d1/1/part-1.parquet", "extracts/d1/2/part-0.parquet", "logs/j1.log"):
        await storage.put(key, chunks(b"x"))
    (tmp_path / INCOMING / "pending").write_bytes(b"x")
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
    (tmp_path / INCOMING).rmdir()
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

    def racing_link(source: Path, target: Path) -> None:
        if next(failures, False):
            raise FileNotFoundError
        real_link(source, target)

    monkeypatch.setattr(os, "link", racing_link)
    assert await storage.put(KEY, chunks(b"x")) == 1


async def test_publishing_gives_up_after_three_attempts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    storage = LocalStorage(tmp_path)

    def missing(source: Path, target: Path) -> None:
        raise FileNotFoundError

    monkeypatch.setattr(os, "link", missing)
    with pytest.raises(FileNotFoundError):
        await storage.put(KEY, chunks(b"x"))
    assert not list((tmp_path / INCOMING).iterdir())
