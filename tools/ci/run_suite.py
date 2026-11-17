# SPDX-License-Identifier: AGPL-3.0-or-later
"""Run a pytest suite that may still be empty (WP-M1-02: suites appear with the first features).

Usage: run_suite.py DIRECTORY ... Runs pytest on the directories; "no test collected" succeeds
with a message saying so, every other outcome is pytest's own.
"""

import subprocess
import sys

NO_TESTS_COLLECTED = 5


def main(argv: list[str]) -> int:
    command = [sys.executable, "-m", "pytest", "--rootdir=.", *argv[1:]]
    result = subprocess.run(command, check=False)
    if result.returncode == NO_TESTS_COLLECTED:
        print(f"No test yet in {', '.join(argv[1:])}.")
        return 0
    return result.returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv))
