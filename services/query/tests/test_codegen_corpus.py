# SPDX-License-Identifier: AGPL-3.0-or-later
"""The S5 corpus against the production engine (WP-M2-24, acceptance criterion 5; S5 report,
`spikes/S5/` at commit 99bdf78): 300 hand-written edits of generated code, labelled before any
matcher was written. The cases are the spike's; the types are the kit's fixture types, standing
for the shapes the spike covered (see the kit's `corpus` module)."""

from collections import Counter
from pathlib import Path

import pytest
from datalab_query.codegen import NoMatch, match
from datalab_query.codegen.kit import corpus

CORPUS = Path(__file__).parent / "codegen_corpus"
NAMES = list(corpus.CORPUS_TYPES)


@pytest.mark.req("FR-CODE-005")
@pytest.mark.parametrize("name", NAMES)
def test_the_corpus_is_the_fifty_labelled_edits_of_the_spike(name: str) -> None:
    cases = corpus.load(CORPUS, name)
    assert len(cases) == corpus.CASES_PER_TYPE
    assert len({c["id"] for c in cases}) == 50 and len({c["code"] for c in cases}) == 50
    assert {c["expected"] for c in cases} >= {"match", "reject"}
    for case in cases:
        assert (case["params"] is None) == (case["expected"] == "reject")


@pytest.mark.req("FR-CODE-005")
@pytest.mark.req("FR-CODE-006")
@pytest.mark.parametrize("name", NAMES)
def test_no_case_of_the_corpus_is_wrongly_accepted_or_wrongly_rejected(name: str) -> None:
    results = {c["id"]: corpus.evaluate(c) for c in corpus.load(CORPUS, name)}
    assert [i for i, r in results.items() if r == "wrongly_accepted"] == []
    assert [i for i, r in results.items() if r == "wrongly_rejected"] == []


@pytest.mark.req("FR-CODE-006")
def test_all_three_hundred_cases_are_counted() -> None:
    counts: Counter[str] = Counter()
    for name in NAMES:
        counts.update(corpus.evaluate(c) for c in corpus.load(CORPUS, name))
    assert sum(counts.values()) == 300
    assert counts["wrongly_accepted"] == 0


@pytest.mark.req("FR-CODE-006")
@pytest.mark.parametrize("name", NAMES)
def test_every_rejected_case_is_refused_with_a_reason_and_none_crashes(name: str) -> None:
    step = corpus.CORPUS_TYPES[name]
    for case in corpus.load(CORPUS, name):
        if case["expected"] != "reject":
            continue
        with pytest.raises(NoMatch) as raised:
            match(step, case["code"], corpus.context_of(case), language=step.language)
        assert raised.value.reason
