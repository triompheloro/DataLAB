# SPDX-License-Identifier: AGPL-3.0-or-later
"""Coverage thresholds of test-strategy.md, "Coverage" (NFR-MNT-002).

Usage: coverage_check.py COVERAGE_DIR [BASELINE]. Reads the reports `just coverage` writes
(python.json from coverage.py, typescript/coverage-summary.json from Vitest, rust.json from
cargo-llvm-cov), then requires 80% of lines per package, 95% of lines and branches in each core
area, and no package more than 0.5 points below BASELINE (the summary of the main branch). Writes
COVERAGE_DIR/summary.json, the baseline of the next comparison.
"""

import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE_LINES = 80.0
CORE_LINES_AND_BRANCHES = 95.0
RATCHET_POINTS = 0.5
# Core areas of test-strategy.md, "Tests first: the core".
CORE_AREAS = (
    "crates/dl-expr/",
    "crates/dl-sheet/",
    "crates/dl-doc/",
    "crates/dl-sync/",
    "services/query/datalab_query/planner/",
    "services/query/datalab_query/security/",
    "services/query/datalab_query/guard/",
    "steps/",
    "services/api/datalab_api/authz/",
    "services/api/datalab_api/auth/",
    "services/api/datalab_api/audit/",
    "services/common/datalab_common/crypto/",
    "services/launcher/",
)


@dataclass
class Counts:
    lines: int = 0
    covered_lines: int = 0
    branches: int = 0
    covered_branches: int = 0
    files: list[str] = field(default_factory=list)

    def add(self, path: str, lines: tuple[int, int], branches: tuple[int, int]) -> None:
        self.lines += lines[0]
        self.covered_lines += lines[1]
        self.branches += branches[0]
        self.covered_branches += branches[1]
        self.files.append(path)

    def line_percent(self) -> float:
        return 100.0 * self.covered_lines / self.lines if self.lines else 100.0

    def branch_percent(self) -> float:
        return 100.0 * self.covered_branches / self.branches if self.branches else 100.0


def relative(path: str) -> str:
    candidate = Path(path)
    return candidate.relative_to(ROOT).as_posix() if candidate.is_absolute() else path


def file_counts(directory: Path) -> dict[str, tuple[tuple[int, int], tuple[int, int]]]:
    """Return lines and branches (total, covered) per repository-relative file."""
    found: dict[str, tuple[tuple[int, int], tuple[int, int]]] = {}
    python = directory / "python.json"
    if python.is_file():
        for name, data in json.loads(python.read_text(encoding="utf-8"))["files"].items():
            s = data["summary"]
            found[relative(name)] = (
                (s["num_statements"], s["covered_lines"]),
                (s.get("num_branches", 0), s.get("covered_branches", 0)),
            )
    typescript = directory / "typescript/coverage-summary.json"
    if typescript.is_file():
        for name, s in json.loads(typescript.read_text(encoding="utf-8")).items():
            if name != "total":
                found[relative(name)] = (
                    (s["lines"]["total"], s["lines"]["covered"]),
                    (s["branches"]["total"], s["branches"]["covered"]),
                )
    rust = directory / "rust.json"
    if rust.is_file():
        # Branch counts are real only with `llvm-cov --branch` on the nightly of `just coverage`.
        for entry in json.loads(rust.read_text(encoding="utf-8"))["data"][0]["files"]:
            s = entry["summary"]
            found[relative(entry["filename"])] = (
                (s["lines"]["count"], s["lines"]["covered"]),
                (s["branches"]["count"], s["branches"]["covered"]),
            )
    return found


def package_of(path: str) -> str:
    parts = path.split("/")
    return (
        "/".join(parts[:2]) if parts[0] in {"services", "packages", "apps", "crates"} else parts[0]
    )


def check(directory: Path, baseline: dict[str, float]) -> tuple[dict[str, float], list[str]]:
    packages: dict[str, Counts] = {}
    areas: dict[str, Counts] = {}
    for path, (lines, branches) in file_counts(directory).items():
        packages.setdefault(package_of(path), Counts()).add(path, lines, branches)
        for area in CORE_AREAS:
            if path.startswith(area):
                areas.setdefault(area, Counts()).add(path, lines, branches)
    summary = {name: round(c.line_percent(), 2) for name, c in sorted(packages.items())}
    problems = []
    for name, percent in summary.items():
        if percent < PACKAGE_LINES:
            problems.append(f"{name}: {percent}% of lines covered, below {PACKAGE_LINES}%")
        previous = baseline.get(name)
        if previous is not None and percent < previous - RATCHET_POINTS:
            problems.append(f"{name}: {percent}% of lines covered, main has {previous}%")
    for area, counts in sorted(areas.items()):
        for kind, percent in (
            ("lines", counts.line_percent()),
            ("branches", counts.branch_percent()),
        ):
            if percent < CORE_LINES_AND_BRANCHES:
                problems.append(
                    f"{area}: {percent:.2f}% of {kind} covered, core areas need "
                    f"{CORE_LINES_AND_BRANCHES}%"
                )
    return summary, problems


def main(argv: list[str]) -> int:
    directory = Path(argv[1])
    baseline_path = Path(argv[2]) if len(argv) > 2 else None
    baseline = {}
    if baseline_path is not None and baseline_path.is_file():
        baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    summary, problems = check(directory, baseline)
    (directory / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    for name, percent in summary.items():
        print(f"{name}: {percent}%")
    for problem in problems:
        print(f"error: {problem}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
