# SPDX-License-Identifier: AGPL-3.0-or-later
"""Spike S1, acceptance criterion 5: the same seed gives identical files."""

import hashlib
from pathlib import Path

import generate


def digest(directory: Path) -> dict[str, str]:
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(directory.iterdir())}


def test_same_seed_gives_identical_files(tmp_path: Path) -> None:
    for name in ("a", "b"):
        generate.generate(tmp_path / name, rows=25_000, seed=7, file_rows=10_000, group_rows=4_000)
    first = digest(tmp_path / "a")
    assert len(first) == 3
    assert first == digest(tmp_path / "b")


def test_other_seed_gives_other_files(tmp_path: Path) -> None:
    for name, seed in (("a", 7), ("b", 8)):
        generate.generate(
            tmp_path / name, rows=10_000, seed=seed, file_rows=10_000, group_rows=4_000
        )
    assert digest(tmp_path / "a") != digest(tmp_path / "b")


def test_layout_is_the_extract_layout(tmp_path: Path) -> None:
    import pyarrow.parquet as pq

    [path] = generate.generate(tmp_path, rows=10_000, seed=1, file_rows=10_000, group_rows=4_000)
    meta = pq.ParquetFile(path).metadata
    assert meta.num_columns == 30
    assert meta.num_rows == 10_000
    assert meta.num_row_groups == 3
    column = meta.row_group(0).column(0)
    assert column.compression == "ZSTD"
    assert column.statistics is not None
    assert column.statistics.min == 0
