# SPDX-License-Identifier: AGPL-3.0-or-later
"""Nothing but the query service reads data (query-engine.md, Principles 1; repository.md)."""

import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
QUERY = ROOT / "services" / "query"
IMPORT = re.compile(
    r"^\s*(?:import|from)\s+(duckdb|pyarrow\.parquet|pyarrow\.dataset)\b", re.MULTILINE
)
READ = re.compile(r"read_parquet|parquet_scan|ParquetFile|pq\.read_table")
EXEMPT = {
    "tests/security",
    "tools/lint",
    "tools/tests",
}  # lint tools and their fixtures name the rule


def python_files() -> list[Path]:
    found: list[Path] = []
    for top in ("services", "packages", "crates", "tools", "tests", "deploy", "steps"):
        found.extend(
            p
            for p in (ROOT / top).rglob("*.py")
            if ".venv" not in p.parts and "node_modules" not in p.parts
        )
    return [
        p for p in found if QUERY not in p.parents and not any(e in p.as_posix() for e in EXEMPT)
    ]


@pytest.mark.req("NFR-PERF-013")
def test_no_file_outside_the_query_service_imports_the_engine_or_a_parquet_reader() -> None:
    offenders = [
        p.relative_to(ROOT).as_posix()
        for p in python_files()
        if IMPORT.search(p.read_text("utf-8"))
    ]
    assert offenders == []


@pytest.mark.req("NFR-PERF-013")
def test_no_file_outside_the_query_service_reads_an_extract() -> None:
    # Writing an extract is WP-M2-02's, and goes through the query service too; a reader of one
    # outside it would break the choke point.
    offenders = [
        p.relative_to(ROOT).as_posix()
        for p in python_files()
        if READ.search(p.read_text("utf-8")) and "tests" not in p.parts
    ]
    assert offenders == []


@pytest.mark.req("NFR-PERF-013")
def test_the_boundary_lint_reserves_duckdb_to_the_query_service() -> None:
    spec = importlib.util.spec_from_file_location(
        "python_boundaries", ROOT / "tools" / "lint" / "python_boundaries.py"
    )
    assert spec is not None
    assert spec.loader is not None
    lint = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(lint)
    assert lint.RESERVED["duckdb"] == "services/query"
    assert lint.check(ROOT) == []
