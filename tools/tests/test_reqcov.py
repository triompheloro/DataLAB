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
    # One run failed and a later one passed: a failure is never hidden by a rerun.
    assert rows["FR-DEMO-005"].endswith("| failed |")


@pytest.mark.req("NFR-MNT-002")
def test_done_work_package_requirements_without_a_passing_test_fail(
    report: tuple[str, list[str]],
) -> None:
    _, problems = report
    failing = sorted(problem.split(":")[0] for problem in problems)
    # FR-DEMO-003 is also listed by a ready package, but WP-M1-01 is done.
    assert failing == ["FR-DEMO-002", "FR-DEMO-003", "FR-DEMO-005", "NFR-DEMO-001"]


@pytest.mark.req("NFR-MNT-002")
def test_backlog_ranges_expand_to_release_one_requirements_only() -> None:
    known = spec_index.requirements(FIXTURE)
    status, listed = spec_index.backlog(FIXTURE, known)["WP-M1-01"]
    assert status == "done"
    # The range stops at -005: FR-DEMO-004 is R2.
    assert listed == {"FR-DEMO-001", "FR-DEMO-002", "FR-DEMO-003", "FR-DEMO-005", "NFR-DEMO-001"}


@pytest.mark.req("NFR-MNT-002")
def test_missing_results_are_reported_as_not_run(tmp_path: Path) -> None:
    text, problems = reqcov.report(FIXTURE, tmp_path)
    assert "| not run |" in text
    assert any(problem.startswith("FR-DEMO-001") for problem in problems)


@pytest.mark.req("NFR-MNT-002")
def test_tests_inside_classes_and_tests_with_repeated_names_match_their_own_result(
    report: tuple[str, list[str]],
) -> None:
    rows = {line.split(" | ")[0].lstrip("| "): line for line in report[0].splitlines()}
    assert rows["FR-DEMO-006"].endswith("| passed |")
    assert rows["FR-DEMO-007"].endswith("| failed |")
    assert rows["FR-DEMO-001"].endswith("| passed |")


@pytest.mark.req("NFR-MNT-002")
def test_the_work_package_a_pull_request_delivers_must_be_covered() -> None:
    _, without = reqcov.report(FIXTURE, FIXTURE / "results")
    _, delivered = reqcov.report(FIXTURE, FIXTURE / "results", "WP-M1-03")
    assert not any(problem.startswith("FR-DEMO-007") for problem in without)
    assert "FR-DEMO-007: listed by WP-M1-03, no passing test" in delivered
    assert not any(problem.startswith("FR-DEMO-006") for problem in delivered)


@pytest.mark.req("NFR-MNT-002")
def test_a_spike_measures_its_requirements_but_does_not_deliver_them() -> None:
    text, done = reqcov.report(FIXTURE, FIXTURE / "results")
    _, delivered = reqcov.report(FIXTURE, FIXTURE / "results", "WP-S1")
    assert not any(problem.startswith("FR-DEMO-007") for problem in done + delivered)
    assert "| FR-DEMO-007 | WP-M1-03, WP-S1 |" in text


@pytest.mark.req("NFR-MNT-002")
def test_an_end_to_end_file_cites_its_user_story() -> None:
    stories = [c for c in spec_index.citations(FIXTURE) if c.identifier == "US-001"]
    assert [c.test for c in stories] == ["the analyst publishes the dashboard"]
    results = reqcov.load_results(FIXTURE / "results")
    assert results["typescript"][stories[0].key] == "passed"


@pytest.mark.req("NFR-MNT-002")
def test_an_unknown_work_package_is_refused(capsys: pytest.CaptureFixture[str]) -> None:
    arguments = ["reqcov.py", str(FIXTURE), "--work-package", "WP-M9-99", "--output", "/dev/null"]
    assert reqcov.main(arguments) == 1
    assert "WP-M9-99 is not in the backlog" in capsys.readouterr().out
