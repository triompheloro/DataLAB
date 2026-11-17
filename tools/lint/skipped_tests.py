# SPDX-License-Identifier: AGPL-3.0-or-later
"""A skipped test needs an issue reference (ci-cd.md, "Required checks", "Tests"; CLAUDE.md 11).

Usage: skipped_tests.py [ROOT]. Fails on every skip, expected failure or ignore marker in a test
file of the three languages whose line does not name an issue as `#123`.
"""

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import spec_index  # The tools folder is not a package: imported after the path is set.

TYPESCRIPT = re.compile(
    r"\b(?:it|test|describe)\.(?:skip|skipIf|runIf|todo|fixme)\b|\bx(?:it|test|describe)\("
)
MARKERS = {
    ".py": re.compile(
        r"pytest\.mark\.(?:skip|skipif|xfail)\b|pytest\.(?:skip|xfail|importorskip)\("
        r"|unittest\.(?:skip|skipIf|skipUnless|expectedFailure)\b"
    ),
    ".ts": TYPESCRIPT,
    ".tsx": TYPESCRIPT,
    ".rs": re.compile(r"#\[ignore\b"),
}
ISSUE = re.compile(r"#\d+")


def problems(root: Path) -> list[str]:
    found = []
    for path in spec_index.test_files(root):
        marker = MARKERS.get(path.suffix)
        if marker is None:
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if marker.search(line) and not ISSUE.search(marker.split(line, 1)[1]):
                where = f"{path.relative_to(root)}:{number}"
                found.append(f"{where}: skipped test without an issue reference (#123)")
    return found


def main(argv: list[str]) -> int:
    found = problems(Path(argv[1]) if len(argv) > 1 else Path())
    for problem in found:
        print(problem)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
