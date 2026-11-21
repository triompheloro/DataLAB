# SPDX-License-Identifier: AGPL-3.0-or-later
"""The sanitiser of user-produced HTML and Markdown (NFR-SEC-010, T-API-10; application-security.md,
"Browser"; #70, decision 9).

The allow-list is `rules.json`, shared with the browser (`packages/sanitiser`): tags, attributes
per tag, and a pattern each kept attribute value must match. Anything else is removed; the
content of `removed_with_content` goes with its element, the text of any other unknown element is
kept. Every link gets `rel="noopener noreferrer"`. Markdown is rendered (CommonMark with tables
and strike-through, raw HTML allowed) and then sanitised like HTML.
"""

import json
import re
from functools import cache
from importlib import resources
from typing import Any, Final

import nh3
from markdown_it import MarkdownIt

RULES: Final[dict[str, Any]] = json.loads(
    resources.files(__package__).joinpath("rules.json").read_text(encoding="utf-8")
)
PATTERNS: Final = {
    name: re.compile(pattern, re.IGNORECASE) for name, pattern in RULES["values"].items()
}

ALLOWED: Final = {tag: frozenset(names) for tag, names in RULES["attributes"].items()}


def _value(element: str, attribute: str, value: str) -> str | None:
    """The value kept, or None to remove the attribute."""
    if element == "a" and attribute == "rel":
        return value  # added by the sanitiser itself
    # Surrounding white space goes, as the browser's sanitiser trims it, before the pattern.
    value = value.strip()
    if attribute not in ALLOWED.get(element, ()):
        return None  # the library's own generic attributes (`lang`, `title`) are not allowed
    pattern = PATTERNS.get(f"{element}.{attribute}")
    if pattern is None or pattern.search(value) is not None:
        return value
    return None


@cache
def _cleaner() -> nh3.Cleaner:
    return nh3.Cleaner(
        tags=set(RULES["tags"]),
        clean_content_tags=set(RULES["removed_with_content"]),
        attributes={tag: set(names) for tag, names in RULES["attributes"].items()},
        # The patterns decide; the schemes they allow are listed for the library's own check.
        url_schemes={"http", "https", "mailto", "data"},
        attribute_filter=_value,
        link_rel=RULES["link_rel"],
        strip_comments=True,
    )


@cache
def _markdown() -> MarkdownIt:
    return MarkdownIt("commonmark", {"html": True}).enable(["table", "strikethrough"])


def html(text: str) -> str:
    """`text` with only the allowed elements, attributes and addresses."""
    return _cleaner().clean(text)


def markdown(text: str) -> str:
    """Markdown rendered to HTML, then sanitised."""
    return html(_markdown().render(text))
