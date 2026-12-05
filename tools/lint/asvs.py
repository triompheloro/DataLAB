# SPDX-License-Identifier: AGPL-3.0-or-later
"""Check docs/04-security/asvs.yaml (NFR-SEC-039; the rules are written in its header).

Usage: asvs.py [FILE_OR_FOLDER] [--source OFFICIAL_FILE] [--release] [--today YYYY-MM-DD]
[--results DIR]. Without a path, checks docs/04-security/asvs.yaml of the repository.
- every level-1 and level-2 requirement has one entry, none twice, with a known chapter;
- a status among met, not_applicable, operator, gap;
- `met`: a control, an existing specification document, existing requirement identifiers, and
  tests that exist (the file holds the function) and, with --results, passed in the reports of
  the test commands;
- `not_applicable` and `operator`: a reason;
- `gap`: an exception, when given, with an owner and a date that is not past; with --release,
  every gap needs one;
- --source: the text and the level of every entry are those of the official file.
"""

import argparse
import datetime
import hashlib
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Final

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
import asvs_file  # noqa: E402 (the tools folder is not a package)
import spec_index  # noqa: E402

ROOT: Final = TOOLS.parent
DEFAULT: Final = ROOT / "docs/04-security/asvs.yaml"
STATUSES: Final = {"met", "not_applicable", "operator", "gap"}
IDENTIFIER: Final = re.compile(r"^V\d{1,2}\.\d{1,2}\.\d{1,2}$")
VALUES: Final = (
    "asvs_version",
    "level",
    "source_tag",
    "source_url",
    "source_sha256",
    "licence",
    "requirement_count",
)


def missing_test(root: Path, test: str) -> str:
    """Why the test named `path::name` cannot be found, or an empty string."""
    path, _, name = test.partition("::")
    if not name:
        return "write it as path::name"
    file = root / path
    if not file.is_file():
        return f"{path} does not exist"
    if name.split("[", 1)[0] not in file.read_text(encoding="utf-8"):
        return f"{path} holds no test {name}"
    return ""


def passed_tests(directory: Path) -> set[str]:
    """The `path::name` of the Python tests that passed in the junit reports of the directory."""

    found: set[str] = set()
    failed: set[str] = set()
    for report in sorted(directory.glob("python*.xml")):
        for case in ET.parse(report).getroot().iter("testcase"):  # noqa: S314 (own report)
            classname, name = case.get("classname", ""), case.get("name", "").split("[", 1)[0]
            path = classname.replace(".", "/")
            key = f"{path}.py::{name}"
            bad = case.find("failure") is not None or case.find("error") is not None
            (failed if bad or case.find("skipped") is not None else found).add(key)
    return found - failed


def check_met(
    root: Path,
    entry: dict[str, Any],
    where: str,
    known: set[str],
    passing: set[str] | None,
) -> list[str]:
    name = entry.get("id")
    found = []
    if not str(entry.get("control", "")).strip():
        found.append(f"{where}: {name} is met with no control")
    spec = str(entry.get("spec", ""))
    if not spec or not (root / spec.split("#", 1)[0]).is_file():
        found.append(f"{where}: {name} is met with no existing specification document")
    requirements = entry.get("requirements") or []
    if not requirements:
        found.append(f"{where}: {name} is met with no requirement of the specification")
    found.extend(
        f"{where}: {name} cites {item}, which the specification does not define"
        for item in requirements
        if item not in known
    )
    tests = entry.get("tests") or []
    if not tests:
        found.append(f"{where}: {name} is met with no test")
    for test in tests:
        if why := missing_test(root, test):
            found.append(f"{where}: {name} is met by a test that does not exist: {why}")
        elif passing is not None and test.split("[", 1)[0] not in passing:
            found.append(f"{where}: {name} is met by a test that did not pass: {test}")
    return found


def check_entry(
    root: Path,
    entry: dict[str, Any],
    where: str,
    known: set[str],
    chapters: set[str],
    options: argparse.Namespace,
    passing: set[str] | None,
) -> list[str]:
    found: list[str] = []
    status = entry.get("status")
    name = entry.get("id")
    if not IDENTIFIER.match(str(name or "")):
        found.append(f"{where}: {name!r} is not a requirement identifier")
    if entry.get("chapter") not in chapters:
        found.append(f"{where}: the chapter {entry.get('chapter')!r} is not listed")
    if not str(entry.get("text", "")).strip():
        found.append(f"{where}: {name} has no text")
    if status not in STATUSES:
        found.append(f"{where}: {name} has status {status!r}, not one of {sorted(STATUSES)}")
    elif status == "met":
        found.extend(check_met(root, entry, where, known, passing))
    elif status == "gap":
        found.extend(check_exception(entry, where, options))
    elif not str(entry.get("reason", "")).strip():
        found.append(f"{where}: {name} is {status} with no reason")
    return found


def check_exception(entry: dict[str, Any], where: str, options: argparse.Namespace) -> list[str]:
    exception = entry.get("exception")
    name = entry.get("id")
    if exception is None:
        if options.release:
            return [f"{where}: {name} is a gap with no exception, which blocks the release"]
        return []
    try:
        expires = datetime.date.fromisoformat(str(exception.get("expires")))
    except ValueError:
        return [f"{where}: the exception of {name} has no valid expiry date"]
    found = []
    if not str(exception.get("owner", "")).strip():
        found.append(f"{where}: the exception of {name} has no owner")
    if expires < options.today:
        found.append(f"{where}: the exception of {name} expired on {expires}")
    return found


def check_source(parsed: asvs_file.AsvsFile, source: Path, name: str) -> list[str]:
    """The entries are the official ones: same set, same level, same text."""
    raw = source.read_bytes()
    found = []
    if hashlib.sha256(raw).hexdigest() != parsed.values.get("source_sha256"):
        found.append(f"{name}: {source.name} is not the file whose checksum the header records")
    official = {
        item["req_id"]: item for item in json.loads(raw)["requirements"] if item["L"] in ("1", "2")
    }
    entries = {entry.get("id"): entry for entry in parsed.requirements}
    found.extend(
        f"{name}: {key} is missing; the edition has it" for key in official.keys() - entries.keys()
    )
    found.extend(
        f"{name}: {key} is not a level-1 or level-2 requirement of the edition"
        for key in entries.keys() - official.keys()
    )
    for key in official.keys() & entries.keys():
        if entries[key].get("text") != official[key]["req_description"]:
            found.append(f"{name}: the text of {key} differs from the official text")
        if str(entries[key].get("level")) != official[key]["L"]:
            found.append(f"{name}: the level of {key} differs from the official level")
    return found


def check_file(
    path: Path, root: Path, options: argparse.Namespace, passing: set[str] | None
) -> list[str]:
    parsed = asvs_file.parse(path)
    found = list(parsed.problems)
    for key in VALUES:
        if key not in parsed.values:
            found.append(f"{path.name}: the header value {key} is missing")
    if parsed.values.get("asvs_version") != "5.0.0":
        found.append(f"{path.name}: asvs_version is not the pinned edition 5.0.0")
    if parsed.values.get("requirement_count") != len(parsed.requirements):
        found.append(
            f"{path.name}: requirement_count says {parsed.values.get('requirement_count')}, "
            f"the file holds {len(parsed.requirements)} entries"
        )
    chapters = {str(chapter.get("id")) for chapter in parsed.chapters}
    found.extend(
        f"{path.name}: the chapter {chapter.get('id')} cites {spec}, which does not exist"
        for chapter in parsed.chapters
        for spec in chapter.get("spec", [])
        if not (root / spec).is_file()
    )
    known = spec_index.defined_identifiers(root)
    seen: set[str] = set()
    for index, entry in enumerate(parsed.requirements):
        where = f"{path.name}:{parsed.lines.get(f'requirements:{index}', 0)}"
        if entry.get("id") in seen:
            found.append(f"{where}: {entry.get('id')} appears twice")
        seen.add(str(entry.get("id")))
        found.extend(check_entry(root, entry, where, known, chapters, options, passing))
    if options.source is not None:
        found.extend(check_source(parsed, options.source, path.name))
    return found


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--release", action="store_true")
    parser.add_argument("--today", type=datetime.date.fromisoformat, default=datetime.date.today())
    parser.add_argument("--results", type=Path)
    parser.add_argument("--root", type=Path, default=ROOT)
    options = parser.parse_args(argv[1:])
    files = sorted(options.path.glob("*.yaml")) if options.path.is_dir() else [options.path]
    passing = passed_tests(options.results) if options.results else None
    problems = [line for file in files for line in check_file(file, options.root, options, passing)]
    for line in problems:
        print(line)
    if not problems:
        print(f"{', '.join(file.name for file in files)}: ASVS mapping consistent")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
