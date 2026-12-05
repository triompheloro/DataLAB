# SPDX-License-Identifier: AGPL-3.0-or-later
"""The review of the threat model against milestone M1 (NFR-SEC-034; WP-M1-24).

The section "Review against milestone M1" of threat-model.md links each reviewed threat to the
tests that prove its control. These tests check the links: every reviewed threat is defined, every
linked test exists, and no threat that a test cites was left out of the review.
"""

import re
from pathlib import Path

import pytest
import spec_index

ROOT = Path(__file__).resolve().parents[2]
MODEL = ROOT / "docs/04-security/threat-model.md"
THREAT = re.compile(r"T-[A-Z]+-\d{2}")
CODE = re.compile(r"`([^`]+)`")


def review_rows() -> list[tuple[list[str], list[str]]]:
    """Each row of the review table: its threat identifiers and its linked tests (`path::name`)."""
    text = MODEL.read_text(encoding="utf-8")
    section = text[text.index("## Review against milestone M1") : text.index("## Accepted risks")]
    rows = []
    for line in section.splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if not line.startswith("| T-") or len(cells) < 4:
            continue
        threats = THREAT.findall(cells[0])
        rows.append((threats, linked_tests(cells[2])))
    return rows


def linked_tests(cell: str) -> list[str]:
    """The tests of a cell: `file::test` names, and `::test` names that continue the last file."""
    tests, current = [], ""
    for code in CODE.findall(cell):
        if code.startswith("::"):
            tests.append(f"{current}{code}")
        elif "::" in code:
            current = code.split("::", 1)[0]
            tests.append(code)
        elif code.endswith(".py"):
            current = code
    return tests


def locate(file: str) -> list[Path]:
    if "/" in file:
        return [ROOT / file]
    return [path for path in ROOT.rglob(file) if "node_modules" not in path.parts]


@pytest.mark.req("NFR-SEC-034")
def test_every_reviewed_threat_is_defined_and_has_a_test() -> None:
    defined = spec_index.threats(ROOT)
    rows = review_rows()
    assert len(rows) >= 25
    for threats, tests in rows:
        assert threats
        assert set(threats) <= defined, threats
        assert tests, threats


@pytest.mark.req("NFR-SEC-034")
def test_every_linked_test_exists() -> None:
    missing = []
    for _, tests in review_rows():
        for test in tests:
            file, _, name = test.partition("::")
            assert name, test
            if not any(
                name in path.read_text(encoding="utf-8") for path in locate(file) if path.is_file()
            ):
                missing.append(test)
    assert missing == []


@pytest.mark.req("NFR-SEC-034")
def test_no_threat_that_a_test_cites_is_left_out_of_the_review() -> None:
    reviewed = {threat for threats, _ in review_rows() for threat in threats}
    cited = {
        citation.identifier
        for citation in spec_index.citations(ROOT)
        if citation.identifier.startswith("T-")
    }
    assert cited <= reviewed, sorted(cited - reviewed)
