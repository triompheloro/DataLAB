# SPDX-License-Identifier: AGPL-3.0-or-later
from pathlib import Path
from unittest import mock

import pytest
import spec_check

FIXTURE = Path(__file__).parent / "fixtures" / "spec"


@pytest.mark.req("NFR-MNT-002")
def test_broken_links_and_headings_are_reported() -> None:
    assert spec_check.link_problems(FIXTURE) == [
        "docs/page.md:3: link to missing file missing.md",
        "docs/page.md:4: link to missing heading #nowhere",
    ]


@pytest.mark.req("NFR-MNT-002")
def test_unknown_identifiers_in_documents_and_tests_are_reported() -> None:
    assert spec_check.identifier_problems(FIXTURE) == [
        "docs/page.md:6: unknown identifier NFR-DEMO-999",
        "services/demo/tests/test_cites_unknown.py: test 'test_cites_an_unknown_requirement' "
        "cites unknown identifier FR-NOPE-001",
    ]


@pytest.mark.req("NFR-MNT-004")
def test_a_mermaid_block_that_does_not_parse_is_reported() -> None:
    problems = spec_check.mermaid_problems(FIXTURE)
    assert len(problems) == 1
    assert problems[0].startswith("docs/page.md:8: Mermaid diagram does not parse")


@pytest.mark.req("NFR-MNT-008")
def test_decision_records_need_continuous_numbers_a_status_and_an_index_entry() -> None:
    assert spec_check.decision_record_problems(FIXTURE) == [
        "docs/02-architecture/adr/0003-third.md: expected number 0002",
        "docs/02-architecture/adr/0003-third.md: no '**Status:**' line with a known value",
        "docs/02-architecture/adr/0003-third.md: not listed in the index README.md",
    ]


@pytest.mark.req("NFR-MNT-008")
def test_the_specification_of_this_repository_passes() -> None:
    assert spec_check.main(["spec_check.py", str(Path(__file__).resolve().parents[2])]) == 0


@pytest.mark.req("NFR-MNT-004")
def test_a_crash_of_the_mermaid_script_fails_the_check(tmp_path: Path) -> None:
    broken = tmp_path / "mermaid_check.mjs"
    broken.write_text('import "a-module-that-does-not-exist";\n', encoding="utf-8")
    with mock.patch.object(spec_check, "__file__", str(broken.with_name("spec_check.py"))):
        problems = spec_check.mermaid_problems(FIXTURE)
    assert len(problems) == 1
    assert problems[0].startswith("Mermaid check could not run")
