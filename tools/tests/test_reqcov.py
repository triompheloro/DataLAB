# SPDX-License-Identifier: AGPL-3.0-or-later
from pathlib import Path

import pytest
import reqcov
import spec_index

FIXTURE = Path(__file__).parent / "fixtures" / "reqcov"


@pytest.fixture
def report() -> tuple[str, list[str]]:
    return reqcov.report(FIXTURE, FIXTURE / "results")


@pytest.mark.req("NFR-MNT-002")
def test_report_lists_every_release_one_requirement_and_no_later_one(
    report: tuple[str, list[str]],
) -> None:
    text, _ = report
    for identifier in ("FR-DEMO-001", "FR-DEMO-002", "FR-DEMO-003", "FR-DEMO-005", "NFR-DEMO-001"):
        assert f"| {identifier} |" in text
    assert "FR-DEMO-004" not in text
    assert "NFR-DEMO-002" not in text


@pytest.mark.req("NFR-MNT-002")
def test_report_shows_the_citing_test_and_its_last_result_in_three_languages(
    report: tuple[str, list[str]],
) -> None:
    rows = {line.split(" | ")[0].lstrip("| "): line for line in report[0].splitlines()}
    assert "test_passes" in rows["FR-DEMO-001"]
    assert rows["FR-DEMO-001"].endswith("| passed |")
    assert "fails on purpose [FR-DEMO-002]" in rows["FR-DEMO-002"]
    assert rows["FR-DEMO-002"].endswith("| failed |")
    assert "computes_the_total_fr_demo_005" in rows["FR-DEMO-005"]
    assert rows["FR-DEMO-005"].endswith("| passed |")


@pytest.mark.req("NFR-MNT-002")
def test_done_work_package_requirements_without_a_passing_test_fail(
    report: tuple[str, list[str]],
) -> None:
    _, problems = report
    failing = sorted(problem.split(":")[0] for problem in problems)
    # FR-DEMO-003 is also listed by a ready package, but WP-M1-01 is done.
    assert failing == ["FR-DEMO-002", "FR-DEMO-003", "NFR-DEMO-001"]


@pytest.mark.req("NFR-MNT-002")
def test_backlog_ranges_expand_to_release_one_requirements_only() -> None:
    known = spec_index.requirements(FIXTURE)
    status, listed = spec_index.backlog(FIXTURE, known)["WP-M1-01"]
    assert status == "done"
    assert listed == {"FR-DEMO-001", "FR-DEMO-002", "FR-DEMO-003", "FR-DEMO-005", "NFR-DEMO-001"}


@pytest.mark.req("NFR-MNT-002")
def test_missing_results_are_reported_as_not_run(tmp_path: Path) -> None:
    text, problems = reqcov.report(FIXTURE, tmp_path)
    assert "| not run |" in text
    assert any(problem.startswith("FR-DEMO-001") for problem in problems)
