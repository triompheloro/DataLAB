# SPDX-License-Identifier: AGPL-3.0-or-later
"""CSV and TSV files: detection of the encoding, delimiter, quote and header, and the overrides of
each (FR-PREP-001, -002).

The `row` of an error is the position of the record in the file, the header and any lines above
it counted, from 1. A line with no cell at all is skipped; a record with another number of cells
than the header is an error, never padded or cut.
"""

import csv
import io
import re
from collections import Counter
from collections.abc import Iterator
from itertools import islice
from pathlib import Path
from typing import Final

from datalab_parser import encoding as encodings
from datalab_parser import limits
from datalab_parser.errors import ParseError
from datalab_parser.table import Source, unique_names
from datalab_parser.values import looks_typed

DELIMITERS: Final = (",", ";", "\t", "|")
QUOTES: Final = ('"', "'", "")
RECORDS_SAMPLED: Final = 100
FIELD_START = re.compile(r"(?:^|[,;\t|])([\"'])", re.MULTILINE)


def detect_quote(text: str) -> str:
    counts = Counter(found[1] for found in FIELD_START.finditer(text))
    return "'" if counts["'"] > counts['"'] else '"'


def _records(text: str, delimiter: str, quote: str) -> list[list[str]]:
    reader = csv.reader(
        io.StringIO(text, newline=""),
        delimiter=delimiter,
        quotechar=quote or '"',
        quoting=csv.QUOTE_MINIMAL if quote else csv.QUOTE_NONE,
    )
    try:
        return list(islice(reader, RECORDS_SAMPLED + 1))
    except csv.Error:
        return []


def detect_delimiter(text: str, quote: str, *, truncated: bool) -> str:
    """The delimiter that splits the most records into the same number (two or more) of cells."""
    best: tuple[int, int] = (0, 0)
    found = ","
    for delimiter in DELIMITERS:
        records = _records(text, delimiter, quote)
        if truncated and len(records) > 1:
            records = records[:-1]  # the last record of a sample may be cut
        widths = Counter(len(record) for record in records if record)
        if not widths:
            continue
        # The widest width among the most frequent: ties go to more columns.
        width, frequency = max(widths.items(), key=lambda item: (item[1], item[0]))
        if width >= 2 and (frequency, width) > best:
            best, found = (frequency, width), delimiter
    return found


def has_header(first: list[str]) -> bool:
    """A header: every cell filled, no two alike, none read as a number, a date or a boolean."""
    if not first or any(cell == "" or looks_typed(cell) for cell in first):
        return False
    return len(set(first)) == len(first)


def _check_single(value: str, allowed: tuple[str, ...], name: str) -> str:
    if value not in allowed:
        raise ParseError("invalid_option", f"unsupported {name}", column=name)
    return value


def _reader(path: Path, encoding: str, delimiter: str, quote: str) -> Iterator[list[str]]:
    csv.field_size_limit(limits.MAX_CELL_CHARACTERS)
    with path.open("r", encoding=encoding, errors="strict", newline="") as handle:
        yield from csv.reader(
            handle,
            delimiter=delimiter,
            quotechar=quote or '"',
            quoting=csv.QUOTE_MINIMAL if quote else csv.QUOTE_NONE,
        )


def open_source(
    path: Path, job: dict[str, object], *, tab: bool
) -> tuple[Source, dict[str, object]]:
    """The source of a delimited file with what was detected and what the overrides decided."""
    sample, truncated = encodings.read_sample(path)
    if not sample:
        raise ParseError("empty_file", "the file is empty")
    override = job.get("encoding")
    encoding = encodings.check(str(override)) if override else encodings.detect(sample, truncated)
    text = encodings.decode_sample(sample, encoding, truncated)
    if text.startswith("﻿"):
        text = text[1:]
    quote = _check_single(str(job["quote"]), QUOTES, "quote") if "quote" in job else None
    if quote is None:
        quote = detect_quote(text)
    if "delimiter" in job:
        delimiter = _check_single(str(job["delimiter"]), DELIMITERS, "delimiter")
    elif tab:
        delimiter = "\t"
    else:
        delimiter = detect_delimiter(text, quote, truncated=truncated)
    records = _records(text, delimiter, quote)
    if truncated and len(records) > 1:
        records = records[:-1]
    rows = [record for record in records if record]
    header_row = job.get("header_row")
    if header_row is None:
        header_row = 1 if rows and has_header(rows[0]) else 0
    detected: dict[str, object] = {
        "format": "tsv" if delimiter == "\t" else "csv",
        "encoding": encoding,
        "delimiter": delimiter,
        "quote": quote,
        "header_row": header_row,
    }
    return _source(path, encoding, delimiter, quote, int(str(header_row))), detected


def _source(path: Path, encoding: str, delimiter: str, quote: str, header_row: int) -> Source:
    warnings: list[dict[str, object]] = []
    width, names = _head(path, encoding, delimiter, quote, header_row)
    named = unique_names(names, warnings)

    def rows() -> Iterator[tuple[int, list[object]]]:
        position = 0
        try:
            for position, record in enumerate(_reader(path, encoding, delimiter, quote), start=1):
                if position <= header_row or not record:
                    continue
                if len(record) != width:
                    raise ParseError(
                        "ragged_row",
                        f"expected {width} cells, found {len(record)}",
                        row=position,
                    )
                yield position, [cell if cell != "" else None for cell in record]
        except UnicodeDecodeError:
            raise ParseError(
                "invalid_encoding", "the file is not valid in this encoding", row=position + 1
            ) from None
        except csv.Error:
            raise ParseError(
                "invalid_csv",
                "a cell is longer than the limit or the quoting is broken",
                row=position + 1,
            ) from None

    return Source(named, rows, texts=True, warnings=warnings)


def _head(
    path: Path, encoding: str, delimiter: str, quote: str, header_row: int
) -> tuple[int, list[str]]:
    """The number of cells of a record, and the column names: those of the header row, or
    `column_<n>` when there is none."""
    position = 0
    try:
        for position, record in enumerate(_reader(path, encoding, delimiter, quote), start=1):
            if header_row:
                if position < header_row:
                    continue
                if not record:
                    raise ParseError("invalid_option", "the header row is empty", row=position)
                return len(record), record
            if record:
                return len(record), [""] * len(record)
    except UnicodeDecodeError:
        raise ParseError(
            "invalid_encoding", "the file is not valid in this encoding", row=position + 1
        ) from None
    except csv.Error:
        raise ParseError(
            "invalid_csv",
            "a cell is longer than the limit or the quoting is broken",
            row=position + 1,
        ) from None
    raise ParseError("empty_file", "the file has no record")
