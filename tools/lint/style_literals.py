# SPDX-License-Identifier: AGPL-3.0-or-later
"""No literal colour, spacing or font size in the style sheets of apps/web (conventions.md,
"Styling"; WP-M1-15, acceptance criterion 6; #77, decision 11).

Usage: style_literals.py [ROOT]. Every declaration of a CSS file under ROOT/apps/web takes its
values from the tokens of packages/ui (`var(--…)`): a hexadecimal colour, a colour function, a
named colour or a length is reported. Code (`.ts`, `.tsx`) is checked by the ESLint rule
`datalab/literal-style`.
"""

import re
import sys
from pathlib import Path

COLOUR = re.compile(
    r"#(?:[0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\(",
    re.IGNORECASE,
)
LENGTH = re.compile(r"(?<![\w-])-?\d*\.?\d+(?:px|rem|em|pt|vh|vw)\b", re.IGNORECASE)
COLOUR_PROPERTY = re.compile(
    r"color|background|border|outline|fill|stroke|shadow|caret|accent", re.IGNORECASE
)
# Words a colour property may hold that are not colours.
KEYWORDS = frozenset(
    {
        "transparent",
        "currentcolor",
        "inherit",
        "initial",
        "unset",
        "revert",
        "none",
        "solid",
        "dashed",
        "dotted",
        "double",
        "auto",
        "inset",
    }
)
DECLARATION = re.compile(r"([a-z-]+)\s*:\s*([^;{}]+)", re.IGNORECASE)


def problems(text: str) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    text = re.sub(r"/\*.*?\*/", lambda m: re.sub(r"[^\n]", " ", m.group()), text, flags=re.DOTALL)
    for match in DECLARATION.finditer(text):
        name, value = match.group(1), re.sub(r"var\([^)]*\)", "", match.group(2))
        line = text.count("\n", 0, match.start()) + 1
        if COLOUR.search(value):
            found.append((line, "a colour"))
        elif LENGTH.search(value):
            found.append((line, "a length"))
        elif COLOUR_PROPERTY.search(name) and any(
            word.lower() not in KEYWORDS for word in re.findall(r"\b[a-z]+\b", value, re.I)
        ):
            found.append((line, "a named colour"))
    return found


def main(argv: list[str]) -> int:
    root = Path(argv[1]) if len(argv) > 1 else Path()
    count = 0
    for path in sorted((root / "apps" / "web").rglob("*.css")):
        if "node_modules" in path.parts or "dist" in path.parts:
            continue
        for line, what in problems(path.read_text(encoding="utf-8")):
            print(
                f"{path.relative_to(root).as_posix()}:{line}: literal style: {what}; use a "
                "token of packages/ui"
            )
            count += 1
    return 1 if count else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
