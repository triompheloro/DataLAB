# SPDX-License-Identifier: AGPL-3.0-or-later
"""Excel files, `.xlsx` and `.xls`, with the choice of sheet, named table or cell range
(FR-PREP-001, -003; application-security.md, "Excel import").

The archive of an `.xlsx` is inspected before any library reads it: how many entries, how large
once decompressed, how dense, and whether an XML part declares an entity or a document type (an
entity bomb). Macros, external links and embedded objects are not read and are reported. Formulas
are never evaluated: the value is the one Excel stored. The `row` of an error is the row of the
sheet.
"""

import datetime
import re
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Final, Protocol

from datalab_parser import limits
from datalab_parser.errors import ParseError
from datalab_parser.table import Rows, Source, unique_names
from datalab_parser.values import looks_typed

ERROR_TEXTS: Final = frozenset(
    {"#NULL!", "#DIV/0!", "#VALUE!", "#REF!", "#NAME?", "#NUM!", "#N/A", "#GETTING_DATA"}
)
RANGE = re.compile(r"([A-Za-z]{1,3})([0-9]{1,7})(?::([A-Za-z]{1,3})([0-9]{1,7}))?")
# A formula that has no value stored with it: `</f></c>`, `<f .../></c>` or an empty `<v>`.
UNCALCULATED = re.compile(rb"</f>\s*</c>|<f[^>]*/>\s*</c>|</f>\s*<v\s*/>|</f>\s*<v>\s*</v>")
OVERLAP: Final = 4096
DROPPED: Final = (
    ("xl/vbaProject.bin", "macros_dropped"),
    ("xl/externalLinks/", "external_links_dropped"),
    ("xl/embeddings/", "embedded_objects_dropped"),
    ("xl/activeX/", "embedded_objects_dropped"),
)
CHUNK: Final = 1 * limits.MIB
OLE_MAGIC: Final = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
Bounds = tuple[int, int, int, int]


class Grid(Protocol):
    def sheets(self) -> list[dict[str, object]]: ...
    def tables(self) -> list[dict[str, str]]: ...
    def used(self, sheet: str) -> Bounds | None:
        """First row, first column, last row, last column holding a value; None when empty."""
        ...

    def cells(self, sheet: str, bounds: Bounds) -> Iterator[tuple[int, list[object]]]: ...
    def close(self) -> None: ...


def column_number(letters: str) -> int:
    number = 0
    for letter in letters.upper():
        number = number * 26 + ord(letter) - 64
    return number


def parse_range(text: str) -> Bounds:
    found = RANGE.fullmatch(text)
    if not found:
        raise ParseError("invalid_option", "not a cell range such as A1:D20", column="range")
    first_column, first_row = column_number(found[1]), int(found[2])
    last_column = column_number(found[3]) if found[3] else first_column
    last_row = int(found[4]) if found[4] else first_row
    low_row, high_row = sorted((first_row, last_row))
    low_column, high_column = sorted((first_column, last_column))
    if low_row < 1 or low_column < 1 or high_column > 16384 or high_row > 1_048_576:
        raise ParseError("invalid_option", "the range is outside a sheet", column="range")
    return low_row, low_column, high_row, high_column


def inspect_archive(path: Path) -> list[dict[str, object]]:
    """Refuse a hostile archive; the warnings for what an `.xlsx` carries that is not read."""
    try:
        archive = zipfile.ZipFile(path)
    except zipfile.BadZipFile, OSError:
        raise ParseError("invalid_excel", "the file is not a valid workbook") from None
    with archive:
        entries = archive.infolist()
        if len(entries) > limits.ZIP_MAX_ENTRIES:
            raise ParseError("archive_too_large", "the archive has too many entries")
        total = 0
        uncalculated = [0]
        for entry in entries:
            name = entry.filename
            if name.startswith("/") or ".." in name.split("/"):
                raise ParseError("invalid_excel", "the archive has an unsafe entry name")
            total += _scan_entry(archive, entry, total, uncalculated)
        names = [entry.filename for entry in entries]
    if "xl/workbook.xml" not in names:
        raise ParseError("invalid_excel", "the file is not a workbook")
    found: dict[str, int] = {}
    for prefix, code in DROPPED:
        count = sum(1 for name in names if name.startswith(prefix))
        if count:
            found[code] = found.get(code, 0) + count
    warnings: list[dict[str, object]] = [
        {"code": code, "count": count} for code, count in found.items()
    ]
    if uncalculated[0]:
        warnings.append({"code": "uncalculated_formulas", "count": uncalculated[0]})
    return warnings


def _scan_entry(
    archive: zipfile.ZipFile, entry: zipfile.ZipInfo, before: int, uncalculated: list[int]
) -> int:
    """Decompress an entry once, counting what really comes out (the sizes of the header can
    lie), and look for a document type in the XML before its root. Returns the bytes."""
    produced = 0
    xml = entry.filename.endswith((".xml", ".rels"))
    sheet = entry.filename.startswith("xl/worksheets/")
    carry = b""
    try:
        with archive.open(entry) as stream:
            while chunk := stream.read(CHUNK):
                if produced == 0 and xml:
                    _refuse_entities(chunk)
                if sheet:
                    window = carry + chunk
                    uncalculated[0] += sum(
                        1 for m in UNCALCULATED.finditer(window) if m.end() > len(carry)
                    )
                    carry = window[-OVERLAP:]
                produced += len(chunk)
                if (
                    produced > limits.ZIP_MAX_ENTRY_BYTES
                    or before + produced > limits.ZIP_MAX_TOTAL_BYTES
                ):
                    raise ParseError("archive_too_large", "the archive is larger than the limit")
    except zipfile.BadZipFile, EOFError, OSError, RuntimeError, NotImplementedError:
        raise ParseError("invalid_excel", "the archive cannot be read") from None
    if produced > limits.ZIP_RATIO_FROM_BYTES and produced > limits.ZIP_MAX_RATIO * max(
        1, entry.compress_size
    ):
        raise ParseError("archive_too_dense", "the archive decompresses beyond the ratio limit")
    return produced


def _refuse_entities(start: bytes) -> None:
    head = start[: limits.XML_PROLOG_BYTES].upper()
    if b"<!ENTITY" in head or b"<!DOCTYPE" in head:
        raise ParseError("unsafe_xml", "an XML part declares entities or a document type")


class XlsxGrid:
    def __init__(self, path: Path) -> None:
        import openpyxl

        try:
            # A file object, not the path: the library judges a path by its extension, and the
            # raw file is stored under a generated name.
            with path.open("rb") as handle:
                self.book = openpyxl.load_workbook(
                    handle,
                    read_only=False,
                    data_only=True,
                    keep_vba=False,
                    keep_links=False,
                    rich_text=False,
                )
        except MemoryError:
            raise ParseError(
                "resource_limit", "the workbook needs more memory than allowed"
            ) from None
        except Exception as error:
            if type(error).__module__.startswith("defusedxml"):
                raise ParseError("unsafe_xml", "an XML part declares entities") from None
            raise ParseError("invalid_excel", "the file is not a valid workbook") from None

    def sheets(self) -> list[dict[str, object]]:
        return [
            {"name": sheet.title, "visible": sheet.sheet_state == "visible"}
            for sheet in self.book.worksheets
        ]

    def tables(self) -> list[dict[str, str]]:
        return [
            {"name": name, "sheet": sheet.title, "range": str(ref)}
            for sheet in self.book.worksheets
            for name, ref in sheet.tables.items()
        ]

    def used(self, sheet: str) -> Bounds | None:
        found: list[int] | None = None
        for number, row in enumerate(self.book[sheet].iter_rows(values_only=True), start=1):
            filled = [i for i, value in enumerate(row, start=1) if value is not None]
            if not filled:
                continue
            if found is None:
                found = [number, filled[0], number, filled[-1]]
            else:
                found = [found[0], min(found[1], filled[0]), number, max(found[3], filled[-1])]
        return None if found is None else (found[0], found[1], found[2], found[3])

    def cells(self, sheet: str, bounds: Bounds) -> Iterator[tuple[int, list[object]]]:
        first_row, first_column, last_row, last_column = bounds
        rows = self.book[sheet].iter_rows(
            min_row=first_row,
            max_row=last_row,
            min_col=first_column,
            max_col=last_column,
            values_only=True,
        )
        width = last_column - first_column + 1
        for number, row in enumerate(rows, start=first_row):
            cells = list(row)
            yield number, cells + [None] * (width - len(cells))

    def close(self) -> None:
        self.book.close()


class XlsGrid:
    """The binary `.xls` format, read by calamine, a library in a memory-safe language, from the
    values stored in the file."""

    def __init__(self, path: Path) -> None:
        from python_calamine import CalamineWorkbook

        if path.stat().st_size > limits.XLS_MAX_BYTES:
            raise ParseError("archive_too_large", "the file is larger than the limit")
        try:
            self.book = CalamineWorkbook.from_path(str(path))
        except MemoryError:
            raise ParseError(
                "resource_limit", "the workbook needs more memory than allowed"
            ) from None
        except Exception:
            raise ParseError("invalid_excel", "the file is not a valid workbook") from None
        self._loaded: dict[str, tuple[int, int, list[list[object]]]] = {}

    def sheets(self) -> list[dict[str, object]]:
        return [
            {"name": sheet.name, "visible": str(sheet.visible).endswith("Visible")}
            for sheet in self.book.sheets_metadata
        ]

    def tables(self) -> list[dict[str, str]]:
        return []

    def _sheet(self, name: str) -> tuple[int, int, list[list[object]]]:
        """The sheet's rows, from its first stored row and column (0-based), read once."""
        if name not in self._loaded:
            try:
                data = self.book.get_sheet_by_name(name)
                first_row, first_column = data.start or (0, 0)
                rows = data.to_python(skip_empty_area=False)
            except MemoryError:
                raise ParseError("resource_limit", "the workbook needs more memory") from None
            except Exception:
                raise ParseError("invalid_excel", "the sheet cannot be read") from None
            self._loaded[name] = (first_row, first_column, rows)
        return self._loaded[name]

    def used(self, sheet: str) -> Bounds | None:
        first_row, first_column, rows = self._sheet(sheet)
        found: list[int] | None = None
        for index, row in enumerate(rows):
            filled = [i for i, value in enumerate(row) if value not in (None, "")]
            if not filled:
                continue
            number = first_row + index + 1
            low, high = first_column + filled[0] + 1, first_column + filled[-1] + 1
            if found is None:
                found = [number, low, number, high]
            else:
                found = [found[0], min(found[1], low), number, max(found[3], high)]
        return None if found is None else (found[0], found[1], found[2], found[3])

    def cells(self, sheet: str, bounds: Bounds) -> Iterator[tuple[int, list[object]]]:
        first_row, first_column, rows = self._sheet(sheet)
        low_row, low_column, high_row, high_column = bounds
        for number in range(low_row, high_row + 1):
            index = number - 1 - first_row
            row = rows[index] if 0 <= index < len(rows) else []
            cells: list[object] = []
            for column in range(low_column, high_column + 1):
                position = column - 1 - first_column
                value = row[position] if 0 <= position < len(row) else None
                cells.append(None if value == "" else value)
            yield number, cells

    def close(self) -> None:
        self._loaded.clear()


def is_xls(sample: bytes) -> bool:
    return sample.startswith(OLE_MAGIC)


def is_zip(sample: bytes) -> bool:
    return sample.startswith(b"PK\x03\x04")


def open_source(
    path: Path, job: dict[str, object], *, xls: bool
) -> tuple[Source, dict[str, object]]:
    warnings: list[dict[str, object]] = (
        # calamine gives an error cell as an empty one: the report says it cannot tell them apart.
        [{"code": "xls_errors_not_distinguished"}] if xls else inspect_archive(path)
    )
    grid: Grid = XlsGrid(path) if xls else XlsxGrid(path)
    sheets = grid.sheets()
    if not sheets:
        raise ParseError("empty_file", "the workbook has no sheet")
    tables = grid.tables()
    sheet, bounds, header_default = _choose(grid, job, sheets, tables)
    used = bounds if bounds is not None else grid.used(sheet)
    if used is None:
        raise ParseError("empty_file", "the selected cells hold no value")
    header_row = job.get("header_row")
    if header_row is None:
        header_row = (
            header_default if header_default is not None else _detect_header(grid, sheet, used)
        )
    header = int(str(header_row))
    names = _names(grid, sheet, used, header, warnings)
    detected: dict[str, object] = {
        "format": "excel",
        "sheet": sheet,
        "sheets": sheets,
        "tables": tables,
        "range": _range_text(used),
        "header_row": header_row,
    }
    errors: set[tuple[int, int]] = set()
    rows = _rows(grid, sheet, used, header, names, errors)

    def error_cells() -> list[dict[str, object]]:
        if not errors:
            return []
        row, position = min(errors)
        return [
            {"code": "error_cells", "count": len(errors), "row": row, "column": names[position]}
        ]

    source = Source(names, rows, texts=False, warnings=warnings, after=error_cells)
    return source, detected


def _rows(
    grid: Grid,
    sheet: str,
    used: Bounds,
    header: int,
    names: list[str],
    errors: set[tuple[int, int]],
) -> Rows:
    """The data rows of the cells: those below the header, with a row that is empty skipped."""
    skip = used[0] + header - 1 if header else used[0] - 1

    def rows() -> Iterator[tuple[int, list[object]]]:
        for number, cells in grid.cells(sheet, used):
            if number <= skip or all(cell is None for cell in cells):
                continue
            for position, cell in enumerate(cells):
                if isinstance(cell, str):
                    if len(cell) > limits.MAX_CELL_CHARACTERS:
                        raise ParseError(
                            "cell_too_large",
                            "a cell is longer than the limit",
                            row=number,
                            column=names[position],
                        )
                    if cell in ERROR_TEXTS:
                        errors.add((number, position))
                elif isinstance(cell, datetime.datetime) and cell.tzinfo is not None:
                    cells[position] = cell.replace(tzinfo=None)
            yield number, cells

    return rows


def _range_text(bounds: Bounds) -> str:
    def letters(number: int) -> str:
        text = ""
        while number:
            number, rest = divmod(number - 1, 26)
            text = chr(65 + rest) + text
        return text

    first_row, first_column, last_row, last_column = bounds
    return f"{letters(first_column)}{first_row}:{letters(last_column)}{last_row}"


def _choose(
    grid: Grid,
    job: dict[str, object],
    sheets: list[dict[str, object]],
    tables: list[dict[str, str]],
) -> tuple[str, Bounds | None, int | None]:
    """The sheet, the cells (None: all that hold a value) and the header row a table implies."""
    names = [str(item["name"]) for item in sheets]
    wanted_sheet = job.get("sheet")
    if wanted_sheet is not None and str(wanted_sheet) not in names:
        raise ParseError("not_found", "no sheet of this name", column="sheet")
    if job.get("table") is not None and job.get("range") is not None:
        raise ParseError("invalid_option", "a table and a range cannot both be chosen")
    if (wanted_table := job.get("table")) is not None:
        if isinstance(grid, XlsGrid):
            raise ParseError(
                "invalid_option", "an .xls workbook has no named table", column="table"
            )
        found = [
            table
            for table in tables
            if table["name"] == str(wanted_table)
            and (wanted_sheet is None or table["sheet"] == str(wanted_sheet))
        ]
        if not found:
            raise ParseError("not_found", "no table of this name", column="table")
        return found[0]["sheet"], parse_range(found[0]["range"]), 1
    visible = [str(item["name"]) for item in sheets if item["visible"]]
    sheet = str(wanted_sheet) if wanted_sheet is not None else (visible or names)[0]
    if (wanted_range := job.get("range")) is not None:
        return sheet, parse_range(str(wanted_range)), None
    return sheet, None, None


def _detect_header(grid: Grid, sheet: str, used: Bounds) -> int:
    for _, cells in grid.cells(sheet, (used[0], used[1], used[0], used[3])):
        if not all(
            isinstance(cell, str) and cell != "" and not looks_typed(cell) for cell in cells
        ):
            return 0
        return 1 if len(set(cells)) == len(cells) else 0
    return 0


def _names(
    grid: Grid, sheet: str, used: Bounds, header_row: int, warnings: list[dict[str, object]]
) -> list[str]:
    width = used[3] - used[1] + 1
    if not header_row:
        return unique_names([""] * width, warnings)
    target = used[0] + header_row - 1
    if target > used[2]:
        raise ParseError(
            "invalid_option", "the header row is outside the cells", column="header_row"
        )
    for _, cells in grid.cells(sheet, (target, used[1], target, used[3])):
        return unique_names(["" if cell is None else _as_name(cell) for cell in cells], warnings)
    return unique_names([""] * width, warnings)


def _as_name(cell: object) -> str:
    from datalab_parser.values import text_of

    return text_of(cell)
