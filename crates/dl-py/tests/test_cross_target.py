# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Python side of the cross-target test (WP-M1-35, #155 decision 6).

Replays the cases native Rust wrote to fixtures/cross_target.json through the `datalab_core`
extension: the materialised bytes must be identical and every refusal must name the same rule,
node and limit (FR-COLLAB-003).
"""

import json
from pathlib import Path
from typing import Any

import datalab_core
import pytest

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "cross_target.json").read_text("utf-8"))
KIND: str = FIXTURE["kind"]
DOCUMENTS: dict[str, Any] = {document["name"]: document for document in FIXTURE["documents"]}


def stored(document: dict[str, Any]) -> tuple[bytes, list[datalab_core.StoredBlock]]:
    state = document["stored"]
    blocks = [(b["path"], b["index"], bytes.fromhex(b["state"])) for b in state["blocks"]]
    return bytes.fromhex(state["root"]), blocks


def as_dict(problem: datalab_core.Problem | None) -> dict[str, Any] | None:
    if problem is None:
        return None
    return {"code": problem.code, "node": problem.node, "limit": problem.limit}


@pytest.mark.req("FR-COLLAB-003")
@pytest.mark.parametrize("document", FIXTURE["documents"], ids=lambda d: d["name"])
def test_materialised_bytes_are_the_native_ones(document: dict[str, Any]) -> None:
    root, blocks = stored(document)
    content = datalab_core.materialise(KIND, root, blocks)
    assert content == document["materialised"].encode("utf-8")


@pytest.mark.req("FR-COLLAB-003")
@pytest.mark.parametrize("case", FIXTURE["updates"], ids=lambda c: c["name"])
def test_updates_are_accepted_or_refused_as_natively(case: dict[str, Any]) -> None:
    root, blocks = stored(DOCUMENTS[FIXTURE["base"]])
    target = case["block"]
    block = None if target is None else (target["path"], target["index"])
    verdict = datalab_core.validate(KIND, root, blocks, bytes.fromhex(case["update"]), block)
    assert as_dict(verdict) == case["problem"]


@pytest.mark.req("FR-COLLAB-003")
@pytest.mark.parametrize("case", FIXTURE["refused"], ids=lambda c: c["name"])
def test_documents_are_refused_as_natively(case: dict[str, Any]) -> None:
    with pytest.raises(datalab_core.DocumentError) as raised:
        datalab_core.materialise(case["kind"], bytes.fromhex(case["root"]), [])
    problem = raised.value.args[0]
    assert isinstance(problem, datalab_core.Problem)
    assert as_dict(problem) == case["problem"]


@pytest.mark.req("FR-COLLAB-003")
def test_a_created_document_is_the_native_empty_one() -> None:
    created = datalab_core.create(KIND, 7)
    empty = DOCUMENTS["empty"]["materialised"].encode("utf-8")
    assert datalab_core.materialise(KIND, created, []) == empty
    assert datalab_core.kinds() == [KIND]
    with pytest.raises(datalab_core.DocumentError):
        datalab_core.create("nope", 7)


@pytest.mark.req("FR-COLLAB-003")
def test_a_problem_compares_by_value_and_shows_its_fields() -> None:
    root, blocks = stored(DOCUMENTS[FIXTURE["base"]])
    one = datalab_core.validate(KIND, root, blocks, b"\xff\x01")
    two = datalab_core.validate(KIND, root, blocks, b"\xff\x01")
    assert one == two
    assert repr(one) == 'Problem(code="malformed", node="", limit=None)'


@pytest.mark.req("FR-COLLAB-003")
def test_updates_merge_into_the_state_the_native_core_reads() -> None:
    """A stored state and the updates after it, merged, materialise as the edited document."""
    root, blocks = stored(DOCUMENTS[FIXTURE["base"]])
    edit = next(case for case in FIXTURE["updates"] if case["name"] == "title_insert")
    merged = datalab_core.merge_updates([root, bytes.fromhex(edit["update"])])
    edited = datalab_core.materialise(KIND, merged, blocks)
    assert edited != datalab_core.materialise(KIND, root, blocks)
    assert datalab_core.materialise(KIND, datalab_core.merge_updates([root]), blocks) == (
        datalab_core.materialise(KIND, root, blocks)
    )
    with pytest.raises(datalab_core.DocumentError) as raised:
        datalab_core.merge_updates([b"\xff"])
    assert raised.value.args[0].code == "malformed"


@pytest.mark.req("FR-VER-002")
@pytest.mark.req("FR-VER-003")
@pytest.mark.parametrize("case", FIXTURE["replacements"], ids=lambda c: c["name"])
def test_replacements_are_the_native_updates(case: dict[str, Any]) -> None:
    """The update turning a state into a content is the same bytes as natively, and applied to the
    state it materialises to exactly that content; a refusal names the same rule and node."""
    root, blocks = stored(DOCUMENTS[case["from"]])
    content = case["content"].encode("utf-8")
    if case["problem"] is not None:
        with pytest.raises(datalab_core.DocumentError) as raised:
            datalab_core.replace(KIND, root, content, case["client"])
        assert as_dict(raised.value.args[0]) == case["problem"]
        return
    update = datalab_core.replace(KIND, root, content, case["client"])
    assert update == bytes.fromhex(case["update"])
    merged = datalab_core.merge_updates([root, update])
    assert datalab_core.materialise(KIND, merged, blocks) == case["materialised"].encode("utf-8")
    assert datalab_core.validate(KIND, root, blocks, update) is None


@pytest.mark.req("FR-VER-002")
@pytest.mark.parametrize("case", FIXTURE["diffs"], ids=lambda c: c["name"])
def test_differences_are_the_native_ones(case: dict[str, Any]) -> None:
    a, b = case["a"].encode("utf-8"), case["b"].encode("utf-8")
    if case["problem"] is not None:
        with pytest.raises(datalab_core.DocumentError) as raised:
            datalab_core.diff(KIND, a, b)
        assert as_dict(raised.value.args[0]) == case["problem"]
        return
    assert datalab_core.diff(KIND, a, b) == case["changes"].encode("utf-8")
