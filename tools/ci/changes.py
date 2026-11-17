# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which kinds of input a change touches, for the path filters of the pipeline (ci-cd.md).

Usage: changes.py BASE HEAD. Prints `docs=…`, `code=…` and `query=…` lines (true or false) for
$GITHUB_OUTPUT. A change is documentation-only when every file is Markdown or under docs/;
anything else counts as code, so an unknown kind of file runs every job.
"""

import subprocess
import sys

QUERY_PATHS = ("services/query/", "crates/dl-expr/", "benchmarks/")


def classify(files: list[str]) -> dict[str, bool]:
    docs = [f for f in files if f.startswith("docs/") or f.endswith(".md")]
    code = [f for f in files if f not in docs]
    return {
        "docs": bool(docs),
        "code": bool(code),
        "query": any(f.startswith(QUERY_PATHS) for f in code),
    }


def main(argv: list[str]) -> int:
    listing = subprocess.run(
        ["git", "diff", "--name-only", f"{argv[1]}...{argv[2]}"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    for name, value in classify(listing.splitlines()).items():
        print(f"{name}={'true' if value else 'false'}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
