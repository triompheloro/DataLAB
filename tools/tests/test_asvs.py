# SPDX-License-Identifier: AGPL-3.0-or-later
"""The ASVS mapping file and its lint (NFR-SEC-039; WP-M1-24)."""

import argparse
import datetime
import json
from pathlib import Path

import asvs
import asvs_file
import asvs_generate
import pytest

ROOT = Path(__file__).resolve().parents[2]
FILE = ROOT / "docs/04-security/asvs.yaml"
FIXTURES = ROOT / "tools/lint/fixtures/asvs"


def options(*, release: bool = False) -> argparse.Namespace:
    return argparse.Namespace(
        release=release, today=datetime.date(2026, 12, 5), source=None, root=ROOT
    )


@pytest.mark.req("NFR-SEC-039")
def test_the_mapping_file_is_consistent_with_the_specification_and_the_tests() -> None:
    assert asvs.check_file(FILE, ROOT, options(), None) == []


@pytest.mark.req("NFR-SEC-039")
def test_the_file_holds_every_level_one_and_two_requirement_of_the_pinned_edition() -> None:
    parsed = asvs_file.parse(FILE)
    levels = [entry["level"] for entry in parsed.requirements]
    assert (levels.count(1), levels.count(2)) == (70, 183)
    assert parsed.values["requirement_count"] == 253
    assert parsed.values["source_sha256"] == asvs_generate.SOURCE_SHA256
    assert "CC BY-SA 4.0" in parsed.values["licence"]


@pytest.mark.req("NFR-SEC-039")
def test_a_met_entry_is_never_left_without_a_test() -> None:
    parsed = asvs_file.parse(FILE)
    met = [entry for entry in parsed.requirements if entry["status"] == "met"]
    assert met
    assert all(entry["tests"] for entry in met)


@pytest.mark.req("NFR-SEC-039")
def test_the_release_gate_refuses_a_gap_without_an_exception() -> None:
    problems = asvs.check_file(FILE, ROOT, options(release=True), None)
    assert problems
    assert all("is a gap with no exception" in problem for problem in problems)


@pytest.mark.req("NFR-SEC-039")
def test_a_test_that_did_not_pass_is_reported_when_results_are_given() -> None:
    parsed = asvs_file.parse(FILE)
    entry = next(entry for entry in parsed.requirements if entry["status"] == "met")
    found = asvs.check_met(ROOT, entry, "x", set(entry["requirements"]), set())
    assert any("did not pass" in problem for problem in found)
    passing = {test.split("[", 1)[0] for test in entry["tests"]}
    assert asvs.check_met(ROOT, entry, "x", set(entry["requirements"]), passing) == []


@pytest.mark.req("NFR-SEC-039")
def test_regenerating_keeps_the_mapping_and_refuses_another_source(tmp_path: Path) -> None:
    fake = tmp_path / "source.json"
    fake.write_text(json.dumps({"requirements": []}), encoding="utf-8")
    with pytest.raises(SystemExit, match="checksum differs"):
        asvs_generate.generate(fake, None)


@pytest.mark.req("NFR-SEC-039")
def test_the_file_is_written_back_unchanged() -> None:
    parsed = asvs_file.parse(FILE)
    assert parsed.problems == []
    assert asvs_file.render(parsed) == FILE.read_text(encoding="utf-8")


@pytest.mark.req("NFR-SEC-039")
def test_every_fixture_is_refused() -> None:
    for fixture in sorted(FIXTURES.glob("*.yaml")):
        if fixture.name == "gap-without-exception.yaml":
            continue  # valid until the release gate
        assert asvs.check_file(fixture, ROOT, options(), None), fixture.name
    gap = FIXTURES / "gap-without-exception.yaml"
    assert asvs.check_file(gap, ROOT, options(), None) == []
    assert asvs.check_file(gap, ROOT, options(release=True), None)
