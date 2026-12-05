# SPDX-License-Identifier: AGPL-3.0-or-later
"""Helpers of the parser suites: files of every format built in code, and the parser run as a
separate process on them, as the sandbox runs it (the real sandbox is in tests/security)."""

import datetime
import io
import json
import os
import subprocess
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

import pyarrow as pa  # type: ignore[import-untyped]  # pyarrow ships no type stubs
import pyarrow.parquet as pq  # type: ignore[import-untyped]  # pyarrow ships no type stubs

ROOT: Final = Path(__file__).resolve().parents[2]
PARSER: Final = ROOT / "images" / "sandbox-parser"
FIXTURES: Final = ROOT / "tests" / "fixtures" / "parser"
LAUNCH: Final = (
    "import sys; sys.path.insert(0, sys.argv[1]); "
    "from datalab_parser.__main__ import main; sys.exit(main())"
)


@dataclass
class Parsed:
    report: dict[str, Any]
    table: pa.Table | None
    seconds_exit: int = 0

    @property
    def ok(self) -> bool:
        return bool(self.report["ok"])

    @property
    def error(self) -> dict[str, Any]:
        return dict(self.report["error"])

    def types(self) -> dict[str, str]:
        return {c["name"]: c["type"] for c in self.report["columns"]}


def run_parser(
    folder: Path, content: bytes, job: dict[str, object] | None = None, *, mode: str = "parse"
) -> Parsed:
    """Run the parser as a fresh interpreter, as the image does (`python -I`), on `content`."""
    folder.mkdir(parents=True, exist_ok=True)
    raw = folder / "original"
    raw.write_bytes(content)
    return run_parser_on(folder, raw, job, mode=mode)


def run_parser_on(
    folder: Path, raw: Path, job: dict[str, object] | None = None, *, mode: str = "parse"
) -> Parsed:
    output = folder / "output"
    output.mkdir(exist_ok=True)
    environment = {
        "DL_PARSE_INPUT": str(raw),
        "DL_PARSE_OUTPUT": str(output),
        "DL_PARSE_JOB": json.dumps({"mode": mode, **(job or {})}),
        "PATH": os.environ.get("PATH", ""),
    }
    done = subprocess.run(  # noqa: S603 - the repository's own parser, fixed arguments
        [sys.executable, "-I", "-c", LAUNCH, str(PARSER)],
        env=environment,
        capture_output=True,
        timeout=240,
        check=False,
    )
    assert done.returncode == 0, done.stderr.decode()[-2000:]
    report = json.loads((output / "report.json").read_text(encoding="utf-8"))
    parquet = output / "parsed.parquet"
    return Parsed(report, pq.read_table(parquet) if parquet.exists() else None)


def csv_bytes(text: str, encoding: str = "utf-8") -> bytes:
    return text.encode(encoding)


def parquet_bytes(table: pa.Table) -> bytes:
    sink = io.BytesIO()
    pq.write_table(table, sink)
    return sink.getvalue()


def workbook_bytes(build: Any) -> bytes:
    """An `.xlsx` made with openpyxl: `build(workbook)` fills it."""
    import openpyxl  # type: ignore[import-untyped]  # openpyxl ships no type stubs

    book = openpyxl.Workbook()
    build(book)
    sink = io.BytesIO()
    book.save(sink)
    return sink.getvalue()


def sales_workbook() -> bytes:
    """Two sheets, the first with a named table (`Sales`, B2:D4) beside other cells."""
    from openpyxl.worksheet.table import Table  # type: ignore[import-untyped]  # no stubs

    def build(book: Any) -> None:
        first = book.active
        first.title = "Report"
        first["A1"] = "A title that is not a table"
        for column, header in zip("BCD", ("sku", "qty", "day"), strict=True):
            first[f"{column}2"] = header
        rows = [
            ("a-1", 3, datetime.datetime(2024, 5, 1)),
            ("b-2", 4, datetime.datetime(2024, 5, 2)),
        ]
        for offset, row in enumerate(rows, start=3):
            for column, value in zip("BCD", row, strict=True):
                first[f"{column}{offset}"] = value
        first.add_table(Table(displayName="Sales", ref="B2:D4"))
        second = book.create_sheet("Other")
        second.append(["k", "v"])
        second.append(["one", 1.5])
        second.append(["two", 2.5])

    return workbook_bytes(build)


def rewritten_zip(
    content: bytes, replace: dict[str, bytes], add: dict[str, bytes] | None = None
) -> bytes:
    """A copy of a zip archive with some entries replaced and some added."""
    sink = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(content)) as source,
        zipfile.ZipFile(sink, "w", zipfile.ZIP_DEFLATED) as target,
    ):
        for entry in source.infolist():
            target.writestr(entry.filename, replace.get(entry.filename, source.read(entry)))
        for name, data in (add or {}).items():
            target.writestr(name, data)
    return sink.getvalue()
