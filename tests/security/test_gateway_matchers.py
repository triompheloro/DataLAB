# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every named matcher the gateway's Caddyfile uses is defined in the same site block: a matcher
used outside its site makes Caddy refuse the configuration and the gateway never starts
(NFR-SEC-008)."""

import re
from pathlib import Path

import pytest

CADDYFILE = (Path(__file__).resolve().parents[2] / "images/gateway/Caddyfile").read_text(
    encoding="utf-8"
)


def site_blocks(text: str) -> dict[str, str]:
    """The top-level blocks of the file, keyed by their address line."""
    blocks: dict[str, str] = {}
    depth = 0
    start = 0
    head = ""
    for index, char in enumerate(text):
        if char == "{":
            if depth == 0:
                line_start = text.rfind("\n", 0, index) + 1
                head = text[line_start:index].strip()
                start = index
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                blocks[head] = text[start : index + 1]
    return blocks


@pytest.mark.req("NFR-SEC-008")
def test_every_matcher_used_in_a_site_is_defined_in_it() -> None:
    blocks = {
        name: body for name, body in site_blocks(CADDYFILE).items() if name.startswith("http")
    }
    assert blocks
    for name, body in blocks.items():
        defined = set(re.findall(r"^\s*(@\w+)\s", body, flags=re.MULTILINE))
        used = set(re.findall(r"(?:^|\s)(@\w+)(?=\s|$)", body, flags=re.MULTILINE))
        missing = used - defined
        assert not missing, f"{name} uses undefined matchers {sorted(missing)}"
