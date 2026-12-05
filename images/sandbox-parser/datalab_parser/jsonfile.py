# SPDX-License-Identifier: AGPL-3.0-or-later
"""JSON files, in both layouts: one object a line, and one array of objects (FR-PREP-001).

The file is read as a stream, one record at a time: a record is never larger than the limit and
the file can be as large as the sandbox allows. The columns are the keys, in the order they first
appear. A nested object or array becomes text (its JSON), and the report says so.
"""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Final, TextIO

from datalab_parser import encoding as encodings
from datalab_parser import limits
from datalab_parser.errors import ParseError
from datalab_parser.table import Source, unique_names
from datalab_parser.values import EXACT_DIGITS, significant_digits

CHUNK: Final = 1 * limits.MIB
MAX_RECORD_CHARACTERS: Final = 16 * limits.MIB
WHITESPACE: Final = " \t\r\n"


def _refuse_constant(_: str) -> object:
    raise ValueError("NaN and Infinity are not JSON")


def _exact_float(literal: str) -> object:
    """A number written with more digits than a float holds exactly stays text, not rounded."""
    return literal if significant_digits(literal) > EXACT_DIGITS else float(literal)


DECODER: Final = json.JSONDecoder(parse_constant=_refuse_constant, parse_float=_exact_float)


def looks_like_json(sample: bytes, encoding: str) -> str | None:
    """`lines` or `array` when the start of a file is JSON of one of the layouts."""
    try:
        text = sample.decode(encoding, errors="ignore").lstrip("﻿" + WHITESPACE)
    except LookupError:
        return None
    # A file that starts like JSON is JSON: if it is broken, the error names the record, which
    # helps more than a table of garbled text.
    if text.startswith("["):
        return "array"
    return "lines" if text.startswith("{") else None


def _lines(path: Path, encoding: str) -> Iterator[tuple[int, object]]:
    with path.open("r", encoding=encoding, newline="") as handle:
        for number, line in enumerate(handle, start=1):
            if len(line) > MAX_RECORD_CHARACTERS:
                raise ParseError("record_too_large", "a line is longer than the limit", row=number)
            if not line.strip():
                continue
            try:
                yield number, DECODER.decode(line.strip())
            except ValueError, RecursionError:
                raise ParseError("invalid_json", "the line is not valid JSON", row=number) from None


class _ArrayReader:
    """The elements of a JSON array, read from a stream a chunk at a time."""

    def __init__(self, handle: TextIO) -> None:
        self.handle = handle
        self.buffer = handle.read(CHUNK).lstrip("\ufeff" + WHITESPACE)
        self.index = 1
        self.end = False

    def _more(self) -> None:
        more = self.handle.read(CHUNK)
        self.end = not more
        self.buffer = self.buffer[self.index :] + more
        self.index = 0

    def _skip_separators(self) -> None:
        while True:
            while self.index < len(self.buffer) and self.buffer[self.index] in WHITESPACE + ",":
                self.index += 1
            if self.index < len(self.buffer) or self.end:
                return
            self._more()

    def element(self, number: int) -> tuple[bool, object]:
        """Whether there is another element, and it."""
        self._skip_separators()
        if self.index >= len(self.buffer):
            raise ParseError("invalid_json", "the array is not closed", row=number)
        if self.buffer[self.index] == "]":
            return False, None
        while True:
            try:
                value, stop = DECODER.raw_decode(self.buffer, self.index)
            except RecursionError:
                raise ParseError(
                    "invalid_json", "the record nests too deeply", row=number
                ) from None
            except ValueError:
                if self.end or len(self.buffer) - self.index > MAX_RECORD_CHARACTERS:
                    raise ParseError(
                        "invalid_json", "the record is not valid JSON", row=number
                    ) from None
                self._more()
                continue
            self.index = stop
            return True, value


def _array(path: Path, encoding: str) -> Iterator[tuple[int, object]]:
    with path.open("r", encoding=encoding, newline="") as handle:
        reader = _ArrayReader(handle)
        if not reader.buffer.startswith("["):
            raise ParseError("invalid_json", "the file is not a JSON array", row=1)
        number = 0
        while True:
            number += 1
            found, value = reader.element(number)
            if not found:
                return
            yield number, value


def _scan(path: Path, encoding: str, layout: str, sample: int | None) -> tuple[list[str], bool]:
    """The keys in order of first appearance, and whether a value was nested."""
    keys: dict[str, None] = {}
    nested = False
    read = _lines if layout == "lines" else _array
    for count, (number, record) in enumerate(read(path, encoding)):
        if sample is not None and count >= sample:
            break
        if not isinstance(record, dict):
            raise ParseError("invalid_json", "the record is not an object", row=number)
        for key, value in record.items():
            keys.setdefault(key, None)
            nested = nested or isinstance(value, dict | list)
        if len(keys) > limits.MAX_COLUMNS:
            raise ParseError("too_many_columns", f"more than {limits.MAX_COLUMNS} columns")
    return list(keys), nested


def open_source(
    path: Path, job: dict[str, object], layout: str, *, sample: int | None
) -> tuple[Source, dict[str, object]]:
    sample_bytes, truncated = encodings.read_sample(path)
    override = job.get("encoding")
    encoding = (
        encodings.check(str(override)) if override else encodings.detect(sample_bytes, truncated)
    )
    keys, nested = _scan(path, encoding, layout, sample)
    if not keys:
        raise ParseError("empty_file", "the file has no record with a key")
    warnings: list[dict[str, object]] = []
    names = unique_names(keys, warnings)
    if nested:
        warnings.append({"code": "nested_values_as_text"})
    read = _lines if layout == "lines" else _array

    def rows() -> Iterator[tuple[int, list[object]]]:
        for number, record in read(path, encoding):
            if not isinstance(record, dict):
                raise ParseError("invalid_json", "the record is not an object", row=number)
            yield number, [_cell(record.get(key)) for key in keys]

    detected: dict[str, object] = {"format": "json", "encoding": encoding, "layout": layout}
    return Source(names, rows, texts=False, warnings=warnings), detected


def _cell(value: object) -> object:
    if isinstance(value, dict | list):
        return json.dumps(value, ensure_ascii=False)
    return value
