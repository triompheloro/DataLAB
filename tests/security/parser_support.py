# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the parser suites of tests/security share: the builders and the process runner of
tests/integration/parsing.py, and the reading of the Parquet files the parser wrote, which only
this folder may do (the query service is the only reader of data, NFR-PERF-013)."""

import importlib.util
import io
import sys
from pathlib import Path
from typing import Any

import pyarrow as pa  # type: ignore[import-untyped]  # pyarrow ships no type stubs
import pyarrow.parquet as pq  # type: ignore[import-untyped]  # pyarrow ships no type stubs

ROOT = Path(__file__).resolve().parents[2]


def _load() -> Any:
    name = "datalab_parser_test_support"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, ROOT / "tests/integration/parsing.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


parsing = _load()
FIXTURES: Path = parsing.FIXTURES
csv_bytes = parsing.csv_bytes
sales_workbook = parsing.sales_workbook
rewritten_zip = parsing.rewritten_zip
LAUNCH: str = parsing.LAUNCH
PARSER: Path = parsing.PARSER


class Parsed:
    """A parser run, with its Parquet file read as a table."""

    def __init__(self, found: Any) -> None:
        self.report: dict[str, Any] = found.report
        self.table: pa.Table | None = pq.read_table(found.parquet) if found.parquet else None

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
    return Parsed(parsing.run_parser(folder, content, job, mode=mode))


def run_parser_on(
    folder: Path, raw: Path, job: dict[str, object] | None = None, *, mode: str = "parse"
) -> Parsed:
    return Parsed(parsing.run_parser_on(folder, raw, job, mode=mode))


def parquet_bytes(table: pa.Table) -> bytes:
    sink = io.BytesIO()
    pq.write_table(table, sink)
    return sink.getvalue()
