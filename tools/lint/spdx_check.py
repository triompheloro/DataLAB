# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fail when a source file does not start with the SPDX line (NFR-MNT-001, conventions.md).

Usage: spdx_check.py [ROOT]. Files are those git tracks or would track under ROOT, so a new file
is checked before it is committed. A shebang line may precede the SPDX line.
"""

import subprocess
import sys
from pathlib import Path

SPDX = "SPDX-License-Identifier: AGPL-3.0-or-later"
SOURCE_SUFFIXES = {
    ".py",
    ".pyi",
    ".rs",
    ".ts",
    ".tsx",
    ".js",
    ".mjs",
    ".cjs",
    ".css",
    ".sh",
    ".sql",
}
SOURCE_NAMES = {"justfile", "Dockerfile"}
# The negative fixture of this check lacks the line on purpose (tools/lint/selftest.py).
EXCLUDED_PREFIXES = ("tools/lint/fixtures/spdx/",)


def source_files(root: Path) -> list[str]:
    listing = subprocess.run(
        ["git", "-C", str(root), "ls-files", "--cached", "--others", "--exclude-standard"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return sorted(
        name
        for name in listing.splitlines()
        if (Path(name).suffix in SOURCE_SUFFIXES or Path(name).name in SOURCE_NAMES)
        and not name.startswith(EXCLUDED_PREFIXES)
        and (root / name).is_file()
    )


def has_spdx_line(path: Path) -> bool:
    with path.open(encoding="utf-8") as stream:
        first = stream.readline()
        if first.startswith("#!"):
            first = stream.readline()
    return SPDX in first


def main(argv: list[str]) -> int:
    root = Path(argv[1]) if len(argv) > 1 else Path()
    missing = [name for name in source_files(root) if not has_spdx_line(root / name)]
    for name in missing:
        print(f"{root / name}: first line must carry '{SPDX}'")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
