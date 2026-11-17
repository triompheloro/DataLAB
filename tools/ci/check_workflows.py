# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pipeline security rules of ci-cd.md for the workflow files (WP-M1-02 criteria 6 and 7).

Usage: check_workflows.py [ROOT]. Fails when a workflow or local action uses a third-party action
not pinned by commit hash or not listed in .github/third-party-actions.txt, when a workflow does
not default to read-only permissions, when a workflow runs on `pull_request_target`, or when a job
on a self-hosted runner can run for a pull request from a fork. Also fails when a required check
of .github/rulesets/main.json is not the name of a job of the pull request workflow.
"""

import json
import re
import sys
from pathlib import Path

USES = re.compile(r"^\s*(?:-\s*)?uses:\s*['\"]?([^'\"\s#]+)", re.MULTILINE)
PINNED = re.compile(r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$")
FORK_GUARD = "github.event.pull_request.head.repo.full_name == github.repository"


def listed_pins(root: Path) -> set[str]:
    text = (root / ".github/third-party-actions.txt").read_text(encoding="utf-8")
    return {line.split()[0] for line in text.splitlines() if line and not line.startswith("#")}


def jobs(text: str) -> list[str]:
    """Split a workflow into the text of each job (two-space indented keys under `jobs:`)."""
    body = text.split("\njobs:\n", 1)[-1]
    return re.split(r"\n(?=  [\w-]+:\n)", body)


def problems_in(path: Path, root: Path, pins: set[str], is_workflow: bool) -> list[str]:
    text = path.read_text(encoding="utf-8")
    where = path.relative_to(root)
    problems = []
    for action in USES.findall(text):
        if action.startswith("./"):
            continue
        if not PINNED.match(action):
            problems.append(f"{where}: action {action} is not pinned by commit hash")
        elif action not in pins:
            problems.append(f"{where}: action {action} is not listed in third-party-actions.txt")
    if not is_workflow:
        return problems
    if not re.search(r"^permissions:\s*\n\s+contents: read\s*$", text, re.MULTILINE):
        problems.append(f"{where}: top-level permissions must be exactly `contents: read`")
    if "pull_request_target" in text:
        problems.append(f"{where}: pull_request_target runs fork code with secrets")
    for job in jobs(text):
        if "self-hosted" in job and "pull_request" in text and FORK_GUARD not in job:
            problems.append(f"{where}: a self-hosted job must not run pull requests from forks")
    return problems


def required_check_problems(root: Path) -> list[str]:
    ruleset = json.loads((root / ".github/rulesets/main.json").read_text(encoding="utf-8"))
    contexts = [
        check["context"]
        for rule in ruleset["rules"]
        if rule["type"] == "required_status_checks"
        for check in rule["parameters"]["required_status_checks"]
    ]
    workflow = (root / ".github/workflows/pull-request.yml").read_text(encoding="utf-8")
    names = set(re.findall(r"^    name: (.+)$", workflow, re.MULTILINE))
    return [
        f".github/rulesets/main.json: required check '{context}' is no job of pull-request.yml"
        for context in contexts
        if context not in names
    ]


def main(argv: list[str]) -> int:
    root = Path(argv[1]) if len(argv) > 1 else Path()
    pins = listed_pins(root)
    problems = []
    for path in sorted((root / ".github/workflows").glob("*.yml")):
        problems += problems_in(path, root, pins, is_workflow=True)
    for path in sorted((root / ".github/actions").rglob("action.yml")):
        problems += problems_in(path, root, pins, is_workflow=False)
    problems += required_check_problems(root)
    for problem in problems:
        print(problem)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
