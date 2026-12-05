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
            "literal-style.tsx",
            "Literal style: a colour is written in apps/web",
            "Literal style: a length is written in apps/web",
            "Literal style: a style attribute in apps/web",
            "visible-text.tsx",
            "Visible text: 'Delete dataset' is written in apps/web",
            "Visible text: the aria-label attribute is written in apps/web",
            "Visible text: the title attribute is written in apps/web",
            "Visible text: a literal child is written in apps/web",
        ],
    ),
    (
        "Literal styles in apps/web style sheets",
        [PYTHON, str(LINT / "style_literals.py"), str(FIXTURES / "css")],
        [
            "literal-style.css:4: literal style: a colour",
            "literal-style.css:5: literal style: a named colour",
            "literal-style.css:6: literal style: a length",
            "literal-style.css:7: literal style: a length",
        ],
    ),
    (
        "ASVS mapping",
        [PYTHON, str(LINT / "asvs.py"), str(FIXTURES / "asvs"), "--today", "2026-12-05"],
        [
            "bad-identifier.yaml:15: '1.1.1' is not a requirement identifier",
            "duplicate-entry.yaml:16: V1.1.1 appears twice",
            "exception-without-owner.yaml:15: the exception of V1.1.1 has no owner",
            "expired-exception.yaml:15: the exception of V1.1.1 expired on 2026-01-31",
            "met-with-missing-test.yaml:15: V1.1.1 is met by a test that does not exist",
            "met-with-unknown-name.yaml:15: V1.1.1 is met by a test that does not exist",
            "met-with-unknown-requirement.yaml:15: V1.1.1 cites NFR-SEC-999",
            "met-without-control.yaml:15: V1.1.1 is met with no control",
            "met-without-specification.yaml:15: V1.1.1 is met with no existing specification",
            "met-without-test.yaml:15: V1.1.1 is met with no test",
            "missing-header-value.yaml: the header value licence is missing",
            "not-applicable-without-reason.yaml:15: V1.1.1 is not_applicable with no reason",
            "operator-without-reason.yaml:15: V1.1.1 is operator with no reason",
            "unknown-chapter.yaml:15: the chapter 'V99' is not listed",
            "unknown-status.yaml:15: V1.1.1 has status 'done'",
            "wrong-count.yaml: requirement_count says 253, the file holds 1 entries",
            "wrong-edition.yaml: asvs_version is not the pinned edition 5.0.0",
        ],
    ),
    (
        "ASVS gap without an exception blocks the release",
        [
            PYTHON,
            str(LINT / "asvs.py"),
            str(FIXTURES / "asvs/gap-without-exception.yaml"),
            "--release",
        ],
        ["V1.1.1 is a gap with no exception, which blocks the release"],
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
