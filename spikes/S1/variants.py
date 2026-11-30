# SPDX-License-Identifier: AGPL-3.0-or-later
"""Rewrite the first files of the reference dataset as extracts with another row-group size or
sort order (the open variations of WP-S1). Usage: variants.py SOURCE_DIR OUT_DIR NAME FILES"""
# ruff: noqa: S608
# S608: the SQL is built from names this spike chose itself.

import sys
from pathlib import Path

import duckdb

VARIANTS: dict[str, tuple[int, str]] = {
    "rg128k-unsorted": (122_880, ""),
    "rg1M-unsorted": (1_000_000, ""),
    "rg4M-unsorted": (4_000_000, ""),
    "rg1M-by-date": (1_000_000, "ORDER BY order_date, id"),
    "rg128k-by-date": (122_880, "ORDER BY order_date, id"),
    "rg1M-by-country-date": (1_000_000, "ORDER BY country, order_date, id"),
}


def build(source: Path, out: Path, name: str, files: int) -> Path:
    group, order = VARIANTS[name]
    target = out / name
    target.mkdir(parents=True, exist_ok=True)
    listing = ", ".join("'" + str(f) + "'" for f in sorted(source.glob("*.parquet"))[:files])
    con = duckdb.connect()
    con.execute("SET threads = 8")
    con.execute("SET memory_limit = '3GB'")
    con.execute(f"SET temp_directory = '{out.resolve() / 'tmp'}'")
    con.execute("SET max_temp_directory_size = '300MB'")
    destination = target / "part-00000.parquet"
    con.execute(
        f"COPY (SELECT * FROM read_parquet([{listing}]) {order}) TO '{destination}' "
        f"(FORMAT parquet, COMPRESSION zstd, COMPRESSION_LEVEL 3, ROW_GROUP_SIZE {group})"
    )
    return target


if __name__ == "__main__":
    print(build(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], int(sys.argv[4])))
