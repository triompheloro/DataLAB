# SPDX-License-Identifier: AGPL-3.0-or-later
"""The limits the parser enforces on itself, inside those of the sandbox (memory, processes,
time, scratch and file size). A limit reached is an error that names it, not a crash."""

from typing import Final

MIB: Final = 1024 * 1024
# Columns of a table, and the length of a column name.
MAX_COLUMNS: Final = 4096
MAX_NAME_CHARACTERS: Final = 255
# One cell, in characters, and one row of text, in bytes.
MAX_CELL_CHARACTERS: Final = 1 * MIB
MAX_ROWS: Final = 200_000_000
# What detection reads, what `inspect` parses, and what the report shows.
DETECT_BYTES: Final = 1 * MIB
SAMPLE_ROWS: Final = 10_000
PREVIEW_ROWS: Final = 20
PREVIEW_CELL_CHARACTERS: Final = 200
PREVIEW_BYTES: Final = 256 * 1024
# A batch of rows written at once: one Parquet row group.
BATCH_ROWS: Final = 65_536
# What the parser writes: the Parquet file (the sandbox's file size limit is the hard stop).
MAX_OUTPUT_BYTES: Final = 2048 * MIB
# Archives (an `.xlsx` is one): decompression is bounded in count, in total size and in ratio.
ZIP_MAX_ENTRIES: Final = 4096
ZIP_MAX_TOTAL_BYTES: Final = 256 * MIB
ZIP_MAX_ENTRY_BYTES: Final = 128 * MIB
ZIP_RATIO_FROM_BYTES: Final = 8 * MIB
ZIP_MAX_RATIO: Final = 100
# The binary `.xls` format is read whole.
XLS_MAX_BYTES: Final = 64 * MIB
# The longest an XML prolog may be before the root element: a DOCTYPE comes before it.
XML_PROLOG_BYTES: Final = 64 * 1024
