# SPDX-License-Identifier: AGPL-3.0-or-later
"""The "Pull request form" required check (ci-cd.md).

Usage: pr_form.py BODY_FILE COMMITS_FILE. BODY_FILE holds the pull request description;
COMMITS_FILE the full messages of its commits separated by NUL characters. Fails when the body
cites no work package, when an unticked checklist line gives no reason, or when a commit has no
Signed-off-by line.
"""

import re
import sys
from pathlib import Path

WORK_PACKAGE = re.compile(r"\bWP-(?:M\d+-\d{2}|S\d+)\b")
UNTICKED = re.compile(r"^\s*[-*] \[ \] (.*)$", re.MULTILINE)
REASON = re.compile(r"not applicable\W+\w", re.IGNORECASE)
SIGN_OFF = re.compile(r"^Signed-off-by: .+ <[^>]+>$", re.MULTILINE)


def problems(body: str, commits: list[str]) -> list[str]:
    found = []
    if not WORK_PACKAGE.search(body):
        found.append("the description cites no work package (WP-…)")
    for line in UNTICKED.findall(body):
        if not REASON.search(line):
            found.append(f"unticked checklist line without 'not applicable' and a reason: {line}")
    for message in commits:
        if message.strip() and not SIGN_OFF.search(message):
            subject = message.strip().splitlines()[0]
            found.append(f"commit without Signed-off-by: {subject}")
    return found


def main(argv: list[str]) -> int:
    body = Path(argv[1]).read_text(encoding="utf-8")
    commits = Path(argv[2]).read_text(encoding="utf-8").split("\0")
    found = problems(body, commits)
    for problem in found:
        print(f"error: {problem}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
