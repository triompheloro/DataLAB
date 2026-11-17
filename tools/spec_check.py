# SPDX-License-Identifier: AGPL-3.0-or-later
"""Specification checks (ci-cd.md, "Required checks", "Specification"; NFR-MNT-008).

Usage: spec_check.py [ROOT]. Checks that links between Markdown files resolve (file and heading),
that every requirement, user story and threat identifier cited in docs/ and in tests exists, that
Mermaid blocks parse, and that the decision records are numbered without gaps, each has a status
and each is listed in the index.
"""

import json
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

import spec_index

LINK = re.compile(r"(?<!!)\[[^\]\n]*\]\(([^)\s]+)\)|^\[[^\]]+\]:\s*(\S+)", re.MULTILINE)
INLINE_CODE = re.compile(r"`[^`\n]*`")
FENCE = re.compile(r"^(```|~~~)")
HEADING = re.compile(r"^#{1,6}\s+(.*?)\s*#*\s*$")
ADR_FILE = re.compile(r"^(\d{4})-[a-z0-9-]+\.md$")
ADR_STATUS = re.compile(r"^\*\*Status:\*\*\s*(Accepted|Superseded|Proposed)\b", re.MULTILINE)
EXTERNAL = ("http://", "https://", "mailto:")


def slug(heading: str) -> str:
    """GitHub's anchor for a heading."""
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading).replace("`", "").lower()
    text = "".join(c for c in text if c in " -_" or unicodedata.category(c)[0] in "LN")
    return text.replace(" ", "-")


def prose(text: str) -> list[tuple[int, str]]:
    """Lines outside fenced code blocks, with inline code removed."""
    lines, fenced = [], False
    for number, line in enumerate(text.splitlines(), start=1):
        if FENCE.match(line.lstrip()):
            fenced = not fenced
            continue
        if not fenced:
            lines.append((number, INLINE_CODE.sub("", line)))
    return lines


def anchors(path: Path) -> set[str]:
    found: set[str] = set()
    counts: dict[str, int] = {}
    for _, line in prose(path.read_text(encoding="utf-8")):
        if match := HEADING.match(line):
            base = slug(match.group(1))
            count = counts.get(base, 0)
            counts[base] = count + 1
            found.add(base if count == 0 else f"{base}-{count}")
    return found


def markdown_files(root: Path) -> list[Path]:
    return [*sorted(root.glob("*.md")), *sorted((root / "docs").rglob("*.md"))]


def link_problems(root: Path) -> list[str]:
    problems = []
    cache: dict[Path, set[str]] = {}
    for path in markdown_files(root):
        for number, line in prose(path.read_text(encoding="utf-8")):
            for inline, reference in LINK.findall(line):
                target = inline or reference
                if target.startswith(EXTERNAL):
                    continue
                file_part, _, anchor = target.partition("#")
                destination = (path.parent / file_part).resolve() if file_part else path
                where = f"{path.relative_to(root)}:{number}"
                if not destination.exists():
                    problems.append(f"{where}: link to missing file {file_part}")
                elif anchor and destination.suffix == ".md":
                    known = cache.setdefault(destination, anchors(destination))
                    if anchor.lower() not in known:
                        problems.append(f"{where}: link to missing heading #{anchor}")
    return problems


def identifier_problems(root: Path) -> list[str]:
    defined = spec_index.defined_identifiers(root)
    problems = []
    for path in markdown_files(root):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            for identifier in spec_index.CITED.findall(line):
                if identifier not in defined:
                    where = f"{path.relative_to(root)}:{number}"
                    problems.append(f"{where}: unknown identifier {identifier}")
    for citation in spec_index.citations(root):
        if citation.identifier not in defined:
            problems.append(
                f"{citation.path}: test '{citation.test}' cites unknown identifier "
                f"{citation.identifier}"
            )
    return problems


def mermaid_blocks(root: Path) -> list[dict[str, str]]:
    blocks = []
    for path in markdown_files(root):
        lines = path.read_text(encoding="utf-8").splitlines()
        start: int | None = None
        for number, line in enumerate(lines, start=1):
            stripped = line.strip()
            if start is None and stripped == "```mermaid":
                start = number
            elif start is not None and stripped == "```":
                source = "\n".join(lines[start : number - 1])
                blocks.append({"location": f"{path.relative_to(root)}:{start}", "source": source})
                start = None
    return blocks


def mermaid_problems(root: Path) -> list[str]:
    blocks = mermaid_blocks(root)
    if not blocks:
        return []
    script = Path(__file__).with_name("mermaid_check.mjs")
    result = subprocess.run(
        ["node", str(script)],
        input=json.dumps(blocks),
        capture_output=True,
        text=True,
        check=False,
        cwd=Path(__file__).resolve().parents[1],
    )
    problems = result.stdout.splitlines()
    # Exit 1 is "some diagram does not parse" only when the diagrams were reported; a crash of
    # the script (missing module, bad input) also exits 1 and must not pass.
    if result.returncode != 0 and not problems:
        return [f"Mermaid check could not run: {result.stderr.strip() or 'no output'}"]
    return problems


def decision_record_problems(root: Path) -> list[str]:
    folder = root / "docs/02-architecture/adr"
    records = sorted(p for p in folder.glob("*.md") if ADR_FILE.match(p.name))
    index = (folder / "README.md").read_text(encoding="utf-8")
    problems = []
    for expected, path in enumerate(records, start=1):
        number = int(path.name[:4])
        if number != expected:
            problems.append(f"{path.relative_to(root)}: expected number {expected:04d}")
        if not ADR_STATUS.search(path.read_text(encoding="utf-8")):
            problems.append(f"{path.relative_to(root)}: no '**Status:**' line with a known value")
        if f"]({path.name})" not in index:
            problems.append(f"{path.relative_to(root)}: not listed in the index README.md")
    return problems


def main(argv: list[str]) -> int:
    root = Path(argv[1]) if len(argv) > 1 else Path()
    problems = [
        *link_problems(root),
        *identifier_problems(root),
        *mermaid_problems(root),
        *decision_record_problems(root),
    ]
    for problem in problems:
        print(problem)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
