# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Python side of the expression parity test (WP-M2-05, acceptance criterion 4).

Replays the whole conformance corpus (tests/conformance/expression/) through the `datalab_core`
extension: each result must be the JSON text that native Rust wrote to
fixtures/expression_parity.json, character for character (FR-EXPR-001, FR-EXPR-009).
"""

import json
from pathlib import Path
from typing import Any

import datalab_core
import pytest

ROOT = Path(__file__).resolve().parents[3]
CORPUS = ROOT / "tests" / "conformance" / "expression"
FIXTURE: dict[str, Any] = json.loads(
    (Path(__file__).parent / "fixtures" / "expression_parity.json").read_text("utf-8")
)


def corpus(name: str) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads((CORPUS / name).read_text("utf-8"))
    return loaded


GRAMMAR = corpus("grammar.json")
TYPING = corpus("typing.json")
REFERENCE = corpus("reference.json")
PARSED = [(c["id"], c["text"]) for c in GRAMMAR["trees"] + GRAMMAR["errors"]] + [
    (c["id"], c["expression"]) for c in REFERENCE["cases"]
]
TYPING_SCHEMA = json.dumps(TYPING["schema"])
REFERENCE_SCHEMA = json.dumps(REFERENCE["schema"])


@pytest.mark.req("FR-EXPR-001")
@pytest.mark.parametrize(("case_id", "text"), PARSED, ids=[case_id for case_id, _ in PARSED])
def test_parsing_gives_the_native_result(case_id: str, text: str) -> None:
    assert datalab_core.parse_expression(text) == FIXTURE["parse"][case_id]


@pytest.mark.req("FR-EXPR-009")
@pytest.mark.parametrize("case", TYPING["cases"], ids=lambda c: c["id"])
def test_checking_gives_the_native_result(case: dict[str, Any]) -> None:
    result = datalab_core.check_expression(
        case["text"], TYPING_SCHEMA, case["context"], case["owner"]
    )
    assert result == FIXTURE["check"][case["id"]]


@pytest.mark.req("FR-EXPR-009")
@pytest.mark.parametrize("case", REFERENCE["cases"], ids=lambda c: c["id"])
def test_checking_the_reference_suite_gives_the_native_result(case: dict[str, Any]) -> None:
    owner = case["dataset"] if case["context"] == "row" else None
    result = datalab_core.check_expression(
        case["expression"], REFERENCE_SCHEMA, case["context"], owner
    )
    assert result == FIXTURE["check"][case["id"]]


@pytest.mark.req("FR-EXPR-004")
def test_the_signatures_are_the_native_ones() -> None:
    assert datalab_core.function_signatures() == FIXTURE["signatures"]
    signatures = json.loads(datalab_core.function_signatures())
    assert len(signatures) >= 150
    assert {s["name"] for s in signatures} >= {"IF", "SUM", "XLOOKUP", "CALCULATE"}


@pytest.mark.req("FR-EXPR-001")
def test_the_fixture_covers_the_whole_corpus() -> None:
    assert set(FIXTURE["parse"]) == {case_id for case_id, _ in PARSED}
    assert set(FIXTURE["check"]) == {c["id"] for c in TYPING["cases"] + REFERENCE["cases"]}


@pytest.mark.req("FR-EXPR-009")
def test_a_refused_call_raises_with_its_code() -> None:
    with pytest.raises(ValueError, match="invalid_schema"):
        datalab_core.check_expression("1", "{", "row")
    with pytest.raises(ValueError, match="unknown_context"):
        datalab_core.check_expression("1", "{}", "measure")
    assert json.loads(datalab_core.check_expression("1", "{}", "cell"))["type"] == "integer"


@pytest.mark.req("FR-EXPR-009")
def test_an_error_has_a_code_and_a_span_in_characters() -> None:
    result = json.loads(datalab_core.parse_expression('"é😀" + ?'))
    assert result["ok"] is False
    assert (result["error"]["code"], result["error"]["start"], result["error"]["end"]) == (
        "unexpected_character",
        7,
        8,
    )
