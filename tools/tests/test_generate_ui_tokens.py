# SPDX-License-Identifier: AGPL-3.0-or-later
"""The generated style sheets of the design tokens (WP-M1-15, acceptance criteria 5 and 7;
#77, decisions 3 and 5)."""

import json
import re

import generate_ui_tokens
import pytest

TOKENS = json.loads(generate_ui_tokens.SOURCE.read_text(encoding="utf-8"))
CSS = generate_ui_tokens.css(TOKENS)
THEMED = {
    *TOKENS["colour"],
    *(f"data-{index + 1}" for index in range(len(TOKENS["data"]["dark"]))),
    *TOKENS["shadow"],
}


def blocks(selector: str) -> list[str]:
    return re.findall(re.escape(selector) + r"\s*\{([^}]*)\}", CSS)


@pytest.mark.req("FR-NAV-007")
def test_the_dark_theme_changes_colours_only_never_a_size() -> None:
    """Switching theme changes no layout (acceptance criterion 5)."""
    found = blocks(':root[data-theme="dark"]') + blocks(':root:not([data-theme="light"])')
    assert len(found) == 2
    for block in found:
        names = set(re.findall(r"--([a-z0-9-]+):", block))
        assert names == THEMED
    assert "color-scheme: dark" in CSS


@pytest.mark.req("FR-NAV-007")
def test_density_changes_sizes_only() -> None:
    [block] = blocks(':root[data-density="comfortable"]')
    assert set(re.findall(r"--([a-z0-9-]+):", block)) == set(TOKENS["density"])


@pytest.mark.req("NFR-USE-002")
def test_no_motion_when_the_user_prefers_reduced_motion() -> None:
    reduced = CSS[CSS.index("prefers-reduced-motion") :]
    assert set(re.findall(r"--(motion-[a-z]+): 0ms;", reduced)) == set(TOKENS["motion"])


@pytest.mark.req("FR-WS-082")
def test_the_fonts_are_the_packages_own_files() -> None:
    """The package loads no font from outside the deployment (acceptance criterion 7)."""
    fonts = generate_ui_tokens.fonts()
    addresses = re.findall(r'url\("([^"]+)"\)', fonts)
    assert len(addresses) == 2 * 3 * 2
    for address in addresses:
        assert address.startswith("../node_modules/@fontsource/")
        assert address.endswith(".woff2")
        path = generate_ui_tokens.SOURCE.parent / address
        assert path.is_file(), address
