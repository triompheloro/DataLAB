# SPDX-License-Identifier: AGPL-3.0-or-later
"""The translation files and their use in the web application (NFR-USE-004; #85, decision 4).

Usage: translations.py [ROOT]. Under ROOT/apps/web/src:
- en.json and fr.json define the same keys; a message with plural forms (an object with an
  `other` entry) is one key, and its forms are named after `Intl.PluralRules` categories;
- every key is used: its exact text appears as a quoted string in a source file (the literal
  argument of `t("…")`, or a key held in a table and typed `MessageKey`);
- every `t("…")` call names a key that exists.
Visible text written outside the files is refused by the ESLint rule `datalab/visible-text`.
"""

import json
import re
import sys
from pathlib import Path
from typing import Any

PLURAL_FORMS = {"zero", "one", "two", "few", "many", "other"}
CALL = re.compile(r"""\bt\(\s*["']([^"'\n]+)["']""")
QUOTED = re.compile(r"""["']([\w.]+)["']""")
SOURCES = ("*.ts", "*.tsx")


def is_plural(value: Any) -> bool:
    return isinstance(value, dict) and isinstance(value.get("other"), str)


def keys(tree: dict[str, Any], prefix: str = "", problems: list[str] | None = None) -> set[str]:
    found: set[str] = set()
    for name, value in tree.items():
        key = f"{prefix}{name}"
        if is_plural(value):
            unknown = sorted(set(value) - PLURAL_FORMS)
            if unknown and problems is not None:
                problems.append(f"{key}: unknown plural forms {', '.join(unknown)}")
            found.add(key)
        elif isinstance(value, dict):
            found |= keys(value, f"{key}.", problems)
        else:
            found.add(key)
    return found


def used(source: Path) -> tuple[dict[str, list[str]], set[str]]:
    """Each key named in a `t("…")` call, with the places that name it; and every quoted text."""
    places: dict[str, list[str]] = {}
    quoted: set[str] = set()
    for pattern in SOURCES:
        for path in sorted(source.rglob(pattern)):
            text = path.read_text(encoding="utf-8")
            quoted |= set(QUOTED.findall(text))
            for match in CALL.finditer(text):
                number = text.count("\n", 0, match.start()) + 1
                places.setdefault(match.group(1), []).append(f"{path}:{number}")
    return places, quoted


def main(argv: list[str]) -> int:
    source = (Path(argv[1]) if len(argv) > 1 else Path()) / "apps/web/src"
    folder = source / "i18n"
    shapes: list[str] = []
    english = keys(json.loads((folder / "en.json").read_text(encoding="utf-8")), "", shapes)
    french = keys(json.loads((folder / "fr.json").read_text(encoding="utf-8")), "", shapes)
    problems = [f"{folder}/{problem}" for problem in shapes]
    problems += [f"{folder}/fr.json: missing key {key}" for key in sorted(english - french)]
    problems += [f"{folder}/en.json: missing key {key}" for key in sorted(french - english)]
    calls, quoted = used(source)
    problems += [f"{folder}/en.json: unused key {key}" for key in sorted(english - quoted)]
    for key in sorted(set(calls) - english):
        problems += [f"{place}: unknown translation key {key}" for place in calls[key]]
    for problem in problems:
        print(problem)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
