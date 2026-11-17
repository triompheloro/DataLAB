# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the specification defines and what the tests cite (test-strategy.md, "Citing requirements").

Shared by reqcov.py (requirement coverage) and spec_check.py (identifiers exist).
"""

import ast
import re
from dataclasses import dataclass
from pathlib import Path

REQUIREMENT_ROW = re.compile(r"^\|\s*((?:FR|NFR)-[A-Z]+-\d{3})\s*\|(.*)\|\s*$")
STORY_HEADING = re.compile(r"^#{2,3}\s+(US-\d{3})\b")
THREAT_ROW = re.compile(r"^\|\s*(T-[A-Z]+-\d{2})\s*\|")
# A cited identifier anywhere in text: requirement, user story or threat.
CITED = re.compile(r"\b(?:(?:FR|NFR)-[A-Z]+-\d{3}|US-\d{3}|T-[A-Z]+-\d{2})\b")
RUST_SUFFIX = re.compile(r"(?:^|_)((?:fr|nfr)_[a-z]+_\d{3}|us_\d{3}|t_[a-z]+_\d{2})(?=_|$)")
TS_TEST = re.compile(r"\b(?:it|test)(?:\.\w+)?\(\s*([\"'`])(.+?)\1")
TS_ID = re.compile(r"\[([A-Z][A-Z0-9-]+)\]")
STORY_FILE = re.compile(r"^(US-\d{3})\b")
BACKLOG_ROW = re.compile(
    r"^\|\s*\[?(WP-[A-Z0-9-]+)\]?[^|]*\|[^|]*\|([^|]*)\|.*\|\s*([a-z ]+?)\s*\|\s*$"
)
BACKLOG_TOKEN = re.compile(r"`((?:FR|NFR)-[A-Z]+-\d{3}|-\d{3})`|(…)")
SKIPPED_DIRS = {"node_modules", ".venv", "target", ".toolchains", "fixtures", ".git", "dist"}


@dataclass(frozen=True)
class Citation:
    """A test that cites an identifier. `key` names the test as the runners' reports do."""

    identifier: str
    language: str
    path: str
    test: str
    key: str


def requirements(root: Path) -> dict[str, str]:
    """Return every requirement identifier with its release (R1 or R2)."""
    found: dict[str, str] = {}
    for path in sorted((root / "docs/01-requirements").glob("*.md")):
        default = "R1" if path.name == "nfr.md" else ""
        for line in path.read_text(encoding="utf-8").splitlines():
            match = REQUIREMENT_ROW.match(line)
            if match is None:
                continue
            cells = [cell.strip() for cell in match.group(2).split("|")]
            if default:
                found[match.group(1)] = "R2" if cells[-1].endswith("(R2)") else default
            else:
                found[match.group(1)] = cells[-1]
    return found


def stories(root: Path) -> set[str]:
    text = (root / "docs/01-requirements/user-stories.md").read_text(encoding="utf-8")
    return {m.group(1) for line in text.splitlines() if (m := STORY_HEADING.match(line))}


def threats(root: Path) -> set[str]:
    text = (root / "docs/04-security/threat-model.md").read_text(encoding="utf-8")
    return {m.group(1) for line in text.splitlines() if (m := THREAT_ROW.match(line))}


def defined_identifiers(root: Path) -> set[str]:
    return set(requirements(root)) | stories(root) | threats(root)


def backlog(root: Path, known: dict[str, str]) -> dict[str, tuple[str, set[str]]]:
    """Return each work package's status and the requirements it lists (ranges expanded)."""
    packages: dict[str, tuple[str, set[str]]] = {}
    text = (root / "docs/07-roadmap/backlog.md").read_text(encoding="utf-8")
    for line in text.splitlines():
        match = BACKLOG_ROW.match(line)
        if match is None:
            continue
        listed: set[str] = set()
        previous = ""
        pending_range = False
        for full, ellipsis in BACKLOG_TOKEN.findall(match.group(2)):
            if ellipsis:
                pending_range = True
                continue
            current = previous.rsplit("-", 1)[0] + full if full.startswith("-") else full
            if pending_range and previous:
                prefix, start = previous.rsplit("-", 1)
                end = int(current.rsplit("-", 1)[1])
                listed |= {
                    f"{prefix}-{n:03d}"
                    for n in range(int(start), end + 1)
                    if known.get(f"{prefix}-{n:03d}") == "R1"
                }
            listed.add(current)
            previous, pending_range = current, False
        packages[match.group(1)] = (match.group(3), listed)
    return packages


def test_files(root: Path) -> list[Path]:
    files = []
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root)
        if SKIPPED_DIRS.intersection(relative.parts) or not path.is_file():
            continue
        name = path.name
        if (
            (name.endswith(".py") and ("tests" in relative.parts or name.startswith("test_")))
            or name.endswith((".test.ts", ".test.tsx", ".spec.ts"))
            or (name.endswith(".rs") and relative.parts[0] == "crates")
        ):
            files.append(path)
    return files


def python_tests(tree: ast.Module) -> list[tuple[str, ast.FunctionDef | ast.AsyncFunctionDef]]:
    """Test functions with their qualified name: `test_x` or `TestThing.test_x`."""
    found = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            found.append((node.name, node))
        elif isinstance(node, ast.ClassDef):
            found += [
                (f"{node.name}.{item.name}", item)
                for item in node.body
                if isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef)
            ]
    return found


def python_citations(path: Path, relative: str) -> list[Citation]:
    module = relative.removesuffix(".py").replace("/", ".")
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found = []
    for name, function in python_tests(tree):
        for decorator in function.decorator_list:
            if (
                isinstance(decorator, ast.Call)
                and isinstance(decorator.func, ast.Attribute)
                and decorator.func.attr == "req"
            ):
                for argument in decorator.args:
                    if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
                        key = f"{module}.{name}"
                        found.append(Citation(argument.value, "python", relative, name, key))
    return found


def typescript_citations(path: Path, relative: str) -> list[Citation]:
    # An end-to-end file is its user story: every test in it cites the story (test-strategy.md).
    story = STORY_FILE.match(path.name) if relative.startswith("tests/e2e/") else None
    found = []
    for match in TS_TEST.finditer(path.read_text(encoding="utf-8")):
        title = match.group(2)
        identifiers = TS_ID.findall(title) + ([story.group(1)] if story else [])
        for identifier in dict.fromkeys(identifiers):
            key = f"{relative}::{title}"
            found.append(Citation(identifier, "typescript", relative, title, key))
    return found


def rust_citations(path: Path, relative: str) -> list[Citation]:
    parts = Path(relative).parts
    # Unit tests run in the crate's binary; crates/<crate>/tests/<name>.rs in a binary <name>.
    binary = path.stem if len(parts) > 3 and parts[2] == "tests" else parts[1].replace("-", "_")
    found = []
    for name in re.findall(r"\bfn\s+(\w+)\s*\(", path.read_text(encoding="utf-8")):
        for suffix in RUST_SUFFIX.findall(name):
            identifier = suffix.upper().replace("_", "-")
            found.append(Citation(identifier, "rust", relative, name, f"{binary}::{name}"))
    return found


def citations(root: Path) -> list[Citation]:
    found: list[Citation] = []
    for path in test_files(root):
        relative = path.relative_to(root).as_posix()
        if path.suffix == ".py":
            found += python_citations(path, relative)
        elif path.suffix == ".rs":
            found += rust_citations(path, relative)
        else:
            found += typescript_citations(path, relative)
    return found
