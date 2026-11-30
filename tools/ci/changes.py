# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which kinds of input a change touches, for the path filters of the pipeline (ci-cd.md).

Usage: changes.py BASE HEAD. Prints `docs=…`, `code=…`, `requirements=…`, `query=…` and
`sandbox=…` lines (true or false) for $GITHUB_OUTPUT. Documentation is docs/ and the Markdown
files at the root; anything else counts as code, so an unknown kind of file runs every job.
`requirements` marks the documents the requirement coverage report reads.
"""

import subprocess
import sys

QUERY_PATHS = ("services/query/", "crates/dl-expr/", "benchmarks/")
# The inputs of the sandbox escape suite (WP-M1-44): the launcher, the sandbox listener, the images,
# the stack's definition, the suite itself and the pipeline that runs it.
SANDBOX_PATHS = (
    "services/common/",
    "services/launcher/",
    "services/api/datalab_api/__main__.py",
    "services/api/datalab_api/sandbox_api/",
    "images/sandbox-",
    "images/launcher/",
    "deploy/",
    "tests/security/sandbox_probes.py",
    "tests/security/test_sandbox_",
    "tests/security/test_launcher_",
    "justfile",
    ".github/workflows/",
    "tools/ci/",
)
REQUIREMENT_PATHS = (
    "docs/01-requirements/",
    "docs/04-security/threat-model.md",
    "docs/07-roadmap/backlog.md",
)


def is_documentation(path: str) -> bool:
    return path.startswith("docs/") or ("/" not in path and path.endswith(".md"))


def classify(files: list[str]) -> dict[str, bool]:
    docs = [f for f in files if is_documentation(f)]
    code = [f for f in files if not is_documentation(f)]
    return {
        "docs": bool(docs),
        "code": bool(code),
        "requirements": any(f.startswith(REQUIREMENT_PATHS) for f in docs),
        "query": any(f.startswith(QUERY_PATHS) for f in code),
        "sandbox": any(f.startswith(SANDBOX_PATHS) for f in code),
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
