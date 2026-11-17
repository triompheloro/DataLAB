# SPDX-License-Identifier: AGPL-3.0-or-later
import json
from pathlib import Path

import coverage_check
import pytest


def write_python_report(directory: Path, files: dict[str, tuple[int, int, int, int]]) -> None:
    report = {
        "files": {
            name: {
                "summary": {
                    "num_statements": lines,
                    "covered_lines": covered,
                    "num_branches": branches,
                    "covered_branches": covered_branches,
                }
            }
            for name, (lines, covered, branches, covered_branches) in files.items()
        }
    }
    (directory / "python.json").write_text(json.dumps(report), encoding="utf-8")


@pytest.mark.req("NFR-MNT-002")
def test_a_package_below_eighty_percent_of_lines_fails(tmp_path: Path) -> None:
    write_python_report(tmp_path, {"services/worker/datalab_worker/run.py": (10, 7, 0, 0)})
    summary, problems = coverage_check.check(tmp_path, {})
    assert summary == {"services/worker": 70.0}
    assert problems == ["services/worker: 70.0% of lines covered, below 80.0%"]


@pytest.mark.req("NFR-MNT-002")
def test_a_core_area_needs_ninety_five_percent_of_lines_and_branches(tmp_path: Path) -> None:
    write_python_report(tmp_path, {"services/api/datalab_api/authz/rules.py": (100, 100, 20, 18)})
    _, problems = coverage_check.check(tmp_path, {})
    assert problems == [
        "services/api/datalab_api/authz/: 90.00% of branches covered, core areas need 95.0%"
    ]


@pytest.mark.req("NFR-MNT-002")
def test_a_package_may_not_drop_more_than_half_a_point_below_main(tmp_path: Path) -> None:
    write_python_report(tmp_path, {"services/worker/datalab_worker/run.py": (1000, 900, 0, 0)})
    _, within = coverage_check.check(tmp_path, {"services/worker": 90.4})
    _, beyond = coverage_check.check(tmp_path, {"services/worker": 90.6})
    assert within == []
    assert beyond == ["services/worker: 90.0% of lines covered, main has 90.6%"]
