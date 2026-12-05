# SPDX-License-Identifier: AGPL-3.0-or-later
# ruff: noqa: S101
# Justification: S101 - assertions are how pytest tests check results (the folder is not tests/)
"""Spike S5: the round trip of generated code, the corpus, and the refusals."""

import json
from typing import Any

import fuzz
import m_ast
import pytest
from common import NoMatch
from evaluate import counts
from gen import CONTEXTS, generate
from paramgen import parameter_sets
from runner import TYPES, evaluate, load, same_params
from techniques import TECHNIQUES
from validate import is_valid

RECOMMENDED = "ast+verify+parse"


@pytest.mark.req("FR-CODE-002")
@pytest.mark.parametrize("step_type", TYPES)
def test_generation_is_deterministic_and_the_sets_are_valid(step_type):
    sets = parameter_sets(step_type)
    assert len(sets) == 100
    assert sets == parameter_sets(step_type)
    for params in sets:
        assert is_valid(step_type, params)
        assert generate(step_type, params) == generate(step_type, json.loads(json.dumps(params)))


@pytest.mark.req("FR-CODE-002")
@pytest.mark.req("FR-CODE-005")
@pytest.mark.parametrize("technique", list(TECHNIQUES))
@pytest.mark.parametrize("step_type", TYPES)
def test_round_trip_gives_identical_parameters(technique, step_type):
    """Acceptance criterion 1: match(generate(p)) == p for 100 generated parameter sets."""
    context = CONTEXTS[step_type]
    for params in parameter_sets(step_type):
        code = generate(step_type, params)
        assert same_params(TECHNIQUES[technique](step_type, code, context), params), code


@pytest.mark.req("FR-CODE-005")
@pytest.mark.parametrize("step_type", TYPES)
def test_corpus_has_fifty_labelled_edits(step_type):
    cases = load(step_type)
    assert len(cases) == 50
    assert len({c["id"] for c in cases}) == 50
    for case in cases:
        assert case["expected"] in ("match", "reject", "either")
        assert (case["params"] is None) == (case["expected"] == "reject")
        assert case["params"] is None or is_valid(step_type, case["params"])
    assert {c["expected"] for c in cases} >= {"match", "reject"}


@pytest.mark.req("FR-CODE-005")
@pytest.mark.req("FR-CODE-006")
@pytest.mark.parametrize("step_type", TYPES)
def test_recommended_technique_wrongly_accepts_nothing_in_the_corpus(step_type):
    """Acceptance criterion 3; a refusal is a clean NoMatch, never a crash."""
    rows = evaluate(TECHNIQUES[RECOMMENDED], step_type)
    assert [r["id"] for r in rows if r["result"] == "wrongly_accepted"] == []
    assert [r["id"] for r in rows if r["outcome"] == "crash"] == []


@pytest.mark.req("FR-CODE-006")
@pytest.mark.parametrize("step_type", TYPES)
def test_every_rejected_edit_is_refused_by_the_recommended_technique(step_type):
    for case in load(step_type):
        if case["expected"] != "reject":
            continue
        with pytest.raises(NoMatch):
            TECHNIQUES[RECOMMENDED](step_type, case["code"], case["context"])


@pytest.mark.req("FR-CODE-005")
def test_the_text_technique_alone_wrongly_accepts_invalid_parameters():
    """Why parameters must be validated: the regenerated text equals the code, the parameters
    are not a step."""
    accepted = {
        r["id"]
        for t in TYPES
        for r in evaluate(TECHNIQUES["text"], t)
        if r["result"] == "wrongly_accepted"
    }
    assert accepted == {
        "rows.filter-31",
        "rows.filter-32",
        "reshape.group-33",
        "reshape.group-34",
        "ml.impute-33",
        "ml.train-38",
    }


def count_wrong(technique: str) -> int:
    return sum(counts(evaluate(TECHNIQUES[technique], t))["wrongly_accepted"] for t in TYPES)


@pytest.mark.req("FR-CODE-005")
def test_verification_catches_a_weakened_matcher(monkeypatch):
    """The suite can fail: break the tree matcher two ways. Alone it then wrongly accepts
    corpus cases; with the regeneration check it does not."""
    assert count_wrong("ast") == 0
    monkeypatch.setattr(m_ast, "only_clauses", lambda select, allowed: None)
    monkeypatch.setattr(
        m_ast, "import_pairs", lambda stmts: {(s.module, s.names[0].name) for s in stmts}
    )  # type: ignore[attr-defined]
    assert count_wrong("ast") > 0
    assert count_wrong("ast+verify") == 0


@pytest.mark.req("FR-CODE-005")
def test_recommended_technique_wrongly_accepts_no_mutant():
    """Mutants of generated code, run on DuckDB: an accepted mutant returns the rows of the
    parameters it was accepted with, and runs."""
    report = fuzz.run_fuzz()
    for step_type, entry in report["types"].items():
        counts_ = entry["techniques"][RECOMMENDED]["counts"]
        assert counts_["crash"] == 0, step_type
        assert counts_.get("different", 0) == 0, step_type
        assert counts_.get("edit_does_not_run", 0) == 0, step_type
        assert entry["mutants"] >= 200


def refused(technique: str, step_type: str, code: str) -> bool:
    context: dict[str, Any] = CONTEXTS[step_type]
    try:
        TECHNIQUES[technique](step_type, code, context)
    except NoMatch:
        return True
    return False


@pytest.mark.req("FR-CODE-006")
def test_sqlglot_tolerates_stray_commas_so_the_tree_alone_accepts_invalid_sql():
    """Finding: the parser drops a doubled comma; the engine's parser does not."""
    code = 'SELECT *\nFROM {input}\nWHERE "A" IN (2, , 6)'
    assert not refused("ast", "rows.filter", code)
    assert refused(RECOMMENDED, "rows.filter", code)
