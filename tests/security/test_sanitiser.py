# SPDX-License-Identifier: AGPL-3.0-or-later
"""The sanitiser of user-produced HTML and Markdown (WP-M1-14 part c, acceptance criterion 4;
NFR-SEC-010, T-API-10; #70, decision 9).

Every payload of a standard cross-site-scripting corpus comes out with only the allowed elements,
attributes and addresses; the allowed formatting is kept; a fuzz target checks the same for any
input, and that sanitising twice changes nothing more.
"""

import json
from html.parser import HTMLParser
from pathlib import Path
from typing import Final

import pytest
from datalab_common import sanitiser
from hypothesis import given, settings
from hypothesis import strategies as st

CORPUS: Final = Path(__file__).parent / "fixtures" / "xss"
FORMATTING: Final = Path(__file__).parent / "fixtures" / "sanitiser-formatting.json"
RULES: Final = sanitiser.RULES


def payloads() -> list[str]:
    found: list[str] = []
    for path in sorted(CORPUS.glob("*.txt")):
        found += [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return found


class Inspector(HTMLParser):
    """Every element and attribute of an HTML text, as the browser's parser would see them."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.faults: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag not in RULES["tags"]:
            self.faults.append(f"element {tag}")
        allowed = set(RULES["attributes"].get(tag, [])) | ({"rel"} if tag == "a" else set())
        for name, value in attrs:
            if name not in allowed:
                self.faults.append(f"attribute {tag}.{name}")
                continue
            pattern = sanitiser.PATTERNS.get(f"{tag}.{name}")
            if pattern is not None and pattern.search(value or "") is None:
                self.faults.append(f"value {tag}.{name}={value!r}")
            if name == "rel" and value != RULES["link_rel"]:
                self.faults.append(f"rel {value!r}")

    handle_startendtag = handle_starttag

    def handle_comment(self, data: str) -> None:
        self.faults.append("comment")


def faults(text: str) -> list[str]:
    inspector = Inspector()
    inspector.feed(text)
    inspector.close()
    return inspector.faults


@pytest.mark.req("NFR-SEC-010")
@pytest.mark.req("T-API-10")
def test_every_payload_of_the_corpus_is_neutralised() -> None:
    corpus = payloads()
    assert len(corpus) > 700
    found = {
        payload: faults(sanitiser.html(payload)) + faults(sanitiser.markdown(payload))
        for payload in corpus
    }
    assert {payload: problems for payload, problems in found.items() if problems} == {}


@pytest.mark.req("NFR-SEC-010")
@pytest.mark.parametrize(
    "case",
    json.loads(FORMATTING.read_text(encoding="utf-8")),
    ids=lambda case: case["name"],
)
def test_the_allowed_formatting_is_kept(case: dict[str, str]) -> None:
    clean = sanitiser.markdown if case["kind"] == "markdown" else sanitiser.html
    assert clean(case["input"]).strip() == case["output"]


@pytest.mark.req("NFR-SEC-010")
@pytest.mark.parametrize(
    ("given_text", "expected"),
    [
        (
            '<a href="https://example.org">x</a>',
            '<a href="https://example.org" rel="noopener noreferrer">x</a>',
        ),
        (
            '<a href="/w/1/dashboards/2">x</a>',
            '<a href="/w/1/dashboards/2" rel="noopener noreferrer">x</a>',
        ),
        (
            '<a href="mailto:a@example.org">x</a>',
            '<a href="mailto:a@example.org" rel="noopener noreferrer">x</a>',
        ),
        ('<a href="#part">x</a>', '<a href="#part" rel="noopener noreferrer">x</a>'),
        ('<a href="//evil.example">x</a>', '<a rel="noopener noreferrer">x</a>'),
        ('<a href="/\\evil.example">x</a>', '<a rel="noopener noreferrer">x</a>'),
        ('<a href="/\n/evil.example">x</a>', '<a rel="noopener noreferrer">x</a>'),
        ('<img src="/\t/evil.example/x.png">', "<img>"),
        ('<a href="ftp://example.org">x</a>', '<a rel="noopener noreferrer">x</a>'),
        ('<a href="data:text/html,x">x</a>', '<a rel="noopener noreferrer">x</a>'),
        ('<img src="https://tracker.example/p.gif">', "<img>"),
        ('<img src="/api/v1/files/1">', '<img src="/api/v1/files/1">'),
        ('<img src="data:image/svg+xml;base64,PHN2Zz4=">', "<img>"),
        ('<code class="language-python other">x</code>', "<code>x</code>"),
        ("<script>alert(1)</script>kept", "kept"),
        ("<svg><a href='/'>in svg</a></svg>after", "after"),
        ("<!-- note -->text", "text"),
    ],
)
def test_links_images_and_classes_follow_the_rules(given_text: str, expected: str) -> None:
    assert sanitiser.html(given_text) == expected


@pytest.mark.req("NFR-SEC-010")
@pytest.mark.req("T-API-10")
@settings(max_examples=500, deadline=None, derandomize=True)
@given(
    st.lists(
        st.one_of(
            st.sampled_from(
                [
                    "<",
                    ">",
                    "/",
                    "=",
                    '"',
                    "'",
                    " ",
                    "\n",
                    "&",
                    ";",
                    "#",
                    ":",
                    "`",
                    "<a ",
                    "<img ",
                    "<script>",
                    "</script>",
                    "<svg>",
                    "<style>",
                    "<!--",
                    "-->",
                    " href=",
                    " src=",
                    " onerror=",
                    " style=",
                    " class=",
                    "javascript:",
                    "data:",
                    "//",
                    "\\",
                    "[x](",
                    ")",
                    "**",
                    "`",
                    "<![CDATA[",
                    "]]>",
                ]
                + RULES["tags"]
            ),
            st.text(max_size=8),
        ),
        max_size=40,
    ).map("".join)
)
def test_fuzz_any_input_comes_out_within_the_allow_list(text: str) -> None:
    once = sanitiser.html(text)
    assert faults(once) == []
    assert sanitiser.html(once) == once
    assert faults(sanitiser.markdown(text)) == []
