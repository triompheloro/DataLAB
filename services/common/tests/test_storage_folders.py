# SPDX-License-Identifier: AGPL-3.0-or-later
"""Whole folders on the local volume: publication in one rename and removal (WP-M2-02)."""

from pathlib import Path

import pytest
from datalab_common.storage import (
    INCOMING,
    InvalidKeyError,
    LocalStorage,
    ObjectExistsError,
    ObjectNotFoundError,
    StorageError,
)

PREFIX = "extracts/d1/1"


def staged(storage: LocalStorage, **files: bytes) -> Path:
    staging = storage.new_staging()
    for name, content in files.items():
        (staging / name).write_bytes(content)
    return staging


@pytest.mark.req("FR-PREP-063")
def test_a_staging_folder_appears_whole_under_its_key_in_one_step(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)
    staging = staged(storage, a=b"1", b=b"2")
    assert not (tmp_path / "extracts").exists()
    storage.publish_folder(staging, PREFIX)
    assert not staging.exists()
    assert sorted(path.name for path in (tmp_path / PREFIX).iterdir()) == ["a", "b"]
    assert storage.local_path(PREFIX) == (tmp_path / PREFIX).resolve()


@pytest.mark.req("FR-PREP-063")
def test_a_folder_is_never_published_over_an_existing_one(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)
    storage.publish_folder(staged(storage, a=b"1"), PREFIX)
    second = staged(storage, a=b"2")
    with pytest.raises(ObjectExistsError):
        storage.publish_folder(second, PREFIX)
    assert (tmp_path / PREFIX / "a").read_bytes() == b"1"
    # Not even over an empty folder, which a plain rename would replace.
    (tmp_path / "extracts/d1/2").mkdir()
    with pytest.raises(ObjectExistsError):
        storage.publish_folder(second, "extracts/d1/2")


@pytest.mark.req("FR-PREP-063")
def test_only_a_staging_folder_of_the_instance_is_published(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)
    (tmp_path / "uploads").mkdir()
    (tmp_path / "uploads" / "x").mkdir()
    with pytest.raises(StorageError):
        storage.publish_folder(tmp_path / "uploads" / "x", PREFIX)
    with pytest.raises(InvalidKeyError):
        storage.publish_folder(staged(storage), "extracts")
    with pytest.raises(InvalidKeyError):
        storage.publish_folder(staged(storage), "extracts/../uploads")


@pytest.mark.req("FR-PREP-063")
def test_a_deleted_folder_leaves_the_key_space_at_once(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)
    storage.publish_folder(staged(storage, a=b"1"), PREFIX)
    storage.delete_folder(PREFIX)
    assert not (tmp_path / PREFIX).exists()
    assert list((tmp_path / INCOMING).rglob("a")) == []
    with pytest.raises(ObjectNotFoundError):
        storage.delete_folder(PREFIX)
    with pytest.raises(InvalidKeyError):
        storage.delete_folder("extracts")


@pytest.mark.req("FR-PREP-063")
def test_a_staging_folder_of_a_stopped_instance_is_removed_by_the_next_one(
    tmp_path: Path,
) -> None:
    first = LocalStorage(tmp_path)
    staging = staged(first, a=b"1")
    # The process stops: its lock goes with it. Simulated by releasing the lock only.
    import os

    os.close(first._lock)
    first._lock = -1
    assert staging.exists()
    LocalStorage(tmp_path)
    assert not staging.exists()
