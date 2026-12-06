# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every code the step framework, the guard and the Python step can refuse with has a message in
English and in French (conventions.md, "User-facing text"; WP-M2-09)."""

import json
from pathlib import Path

import pytest
from datalab_query.guard import REASONS
from datalab_query.planner.materialise import RESULT_CODES
from datalab_query.planner.recipe import RECIPE_CODES
from datalab_query.planner.steptypes import PROBLEM_CODES

MESSAGES = Path(__file__).resolve().parents[2] / "common" / "datalab_common" / "messages"


@pytest.mark.req("FR-PREP-047")
@pytest.mark.parametrize("language", ["en", "fr"])
def test_every_refusal_code_has_a_message(language: str) -> None:
    fields = json.loads((MESSAGES / f"{language}.json").read_text(encoding="utf-8"))["fields"]
    codes = {*REASONS, *RESULT_CODES, *RECIPE_CODES, *PROBLEM_CODES}
    assert codes
    assert sorted(code for code in codes if not fields.get(code)) == []


@pytest.mark.req("FR-PREP-047")
def test_the_french_messages_are_not_the_english_ones() -> None:
    en = json.loads((MESSAGES / "en.json").read_text(encoding="utf-8"))["fields"]
    fr = json.loads((MESSAGES / "fr.json").read_text(encoding="utf-8"))["fields"]
    codes = {*REASONS, *RESULT_CODES, *RECIPE_CODES, *PROBLEM_CODES}
    assert sorted(code for code in codes if en[code] == fr[code]) == []
