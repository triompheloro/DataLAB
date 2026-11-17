# SPDX-License-Identifier: AGPL-3.0-or-later
"""Server messages in English and French, chosen from `Accept-Language` (NFR-USE-004).

The messages are in `messages/en.json` and `messages/fr.json`, which define the same keys.
"""

import json
from functools import cache
from importlib.resources import files
from typing import Final

LANGUAGES: Final = ("en", "fr")
DEFAULT: Final = "en"


@cache
def catalogue(language: str) -> dict[str, object]:
    text = files("datalab_common").joinpath("messages", f"{language}.json").read_text("utf-8")
    loaded: dict[str, object] = json.loads(text)
    return loaded


def negotiate(accept_language: str | None) -> str:
    """The supported language the client prefers most (RFC 9110 weights), or English."""
    best, best_weight = DEFAULT, 0.0
    for item in (accept_language or "").split(","):
        tag, _, parameters = item.strip().partition(";")
        weight = 1.0
        if parameters.strip().startswith("q="):
            try:
                weight = float(parameters.strip()[2:])
            except ValueError:
                continue
        language = tag.strip().lower().split("-")[0]
        # Only a strictly higher weight wins, so the first of equally weighted entries is kept.
        if language in LANGUAGES and 0 < weight <= 1 and weight > best_weight:
            best, best_weight = language, weight
    return best


def message(language: str, key: str) -> str:
    """The message at dotted `key`; a missing key is a programming error caught by the tests."""
    node: object = catalogue(language if language in LANGUAGES else DEFAULT)
    for part in key.split("."):
        if not isinstance(node, dict) or part not in node:
            raise KeyError(f"no message '{key}'")
        node = node[part]
    if not isinstance(node, str):
        raise KeyError(f"'{key}' is not a message")
    return node
