# SPDX-License-Identifier: AGPL-3.0-or-later
"""Translation files define the same keys in English and French (supports NFR-USE-004).

Usage: translations.py [ROOT]. Compares the flattened keys of ROOT/apps/web/src/i18n/en.json and
fr.json. Unused keys and visible text outside the files are checked from the first screens on.
"""

import json
import sys
from pathlib import Path
from typing import Any


def keys(tree: dict[str, Any], prefix: str = "") -> set[str]:
    found: set[str] = set()
    for name, value in tree.items():
        key = f"{prefix}{name}"
        found |= keys(value, f"{key}.") if isinstance(value, dict) else {key}
    return found


def main(argv: list[str]) -> int:
    folder = (Path(argv[1]) if len(argv) > 1 else Path()) / "apps/web/src/i18n"
    english = keys(json.loads((folder / "en.json").read_text(encoding="utf-8")))
    french = keys(json.loads((folder / "fr.json").read_text(encoding="utf-8")))
    problems = [f"fr.json: missing key {key}" for key in sorted(english - french)]
    problems += [f"en.json: missing key {key}" for key in sorted(french - english)]
    for problem in problems:
        print(f"{folder}/{problem}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
