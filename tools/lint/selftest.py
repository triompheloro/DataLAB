# SPDX-License-Identifier: AGPL-3.0-or-later
"""Negative tests of the lint configuration (WP-M1-01, acceptance criteria 2 and 3).

Each check runs on its fixture under tools/lint/fixtures, which breaks the rule on purpose. The
self-test fails when a check passes on its fixture or does not name the expected problem.
"""

import subprocess
import sys
from pathlib import Path

LINT = Path(__file__).parent
FIXTURES = LINT / "fixtures"
PYTHON = sys.executable

CASES: list[tuple[str, list[str], list[str]]] = [
    (
        "SPDX line",
        [PYTHON, str(LINT / "spdx_check.py"), str(FIXTURES / "spdx")],
        ["missing_header.py"],
    ),
    (
        "Python module boundaries",
        [PYTHON, str(LINT / "python_boundaries.py"), str(FIXTURES / "python")],
        [
            "reads_internals.py:3: module boundary: import only datalab_api.authz.service",
            "imports_upward.py:3: module boundary: catalogue cannot depend on jobs",
            "opens_duckdb.py:3: module boundary: only services/query imports duckdb",
            "imports_module.py:3: module boundary: db defines tables and imports no module",
            "raw_driver.py:3: module boundary: only services/common imports asyncpg",
        ],
    ),
    (
        "SQL built from values",
        [PYTHON, str(LINT / "sql_strings.py"), str(FIXTURES / "sql")],
        [
            "builds_sql.py:7: SQL built by interpolation",
            "builds_sql.py:11: SQL built by interpolation",
            "builds_sql.py:15: SQL built by interpolation",
            "builds_sql.py:20: SQL built by interpolation",
            "builds_sql.py:27: SQL built by interpolation",
            "builds_sql.py:31: SQL built by interpolation",
            "builds_sql.py:35: SQL built by interpolation",
            "builds_sql.py:39: SQL built by interpolation",
            "builds_sql.py:43: SQL built by interpolation",
            "builds_sql.py:51: SQL built by interpolation",
            "builds_sql.py:55: SQL built by interpolation",
            "builds_sql.py:59: SQL built by interpolation",
            "builds_sql.py:64: SQL built by interpolation",
            "builds_sql.py:68: SQL built by interpolation",
            "builds_sql.py:72: SQL built by interpolation",
            "builds_sql.py:78: SQL built by interpolation",
        ],
    ),
    (
        "Rust crate boundaries",
        [PYTHON, str(LINT / "rust_boundaries.py"), str(FIXTURES / "rust")],
        ["dl-expr cannot depend on dl-doc", "dl-doc must use the workspace lints"],
    ),
    (
        "TypeScript module boundaries",
        ["pnpm", "exec", "eslint", "--no-ignore", str(FIXTURES / "ts")],
        [
            "imports-dashboard.ts",
            "not editors/dashboard (rule 2)",
            "uses-fetch.ts",
            "packages/ui imports nothing from DataLab (rule 1)",
            "'fetch' is used only in packages/api-client",
        ],
    ),
]


def main() -> int:
    failures = 0
    for title, command, expected in CASES:
        result = subprocess.run(command, capture_output=True, text=True, check=False)
        output = result.stdout + result.stderr
        missing = [text for text in expected if text not in output]
        if result.returncode == 0 or missing:
            failures += 1
            print(f"FAIL {title}: exit code {result.returncode}, not reported: {missing}")
            print(output)
        else:
            print(f"ok   {title}: the fixture is refused")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
