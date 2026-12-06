# SPDX-License-Identifier: AGPL-3.0-or-later
"""The engine-parser gate (steps.md, "Generation and matching"; WP-M2-24, acceptance criterion 4;
FR-CODE-005, -006): text that SQLGlot reads and DuckDB's own parser refuses is refused, and the
text is parsed, never run."""

import pytest
from datalab_query.guard import EngineRejectedError, check_engine_parses

INPUTS = {"input": "__in_input__"}


@pytest.mark.req("FR-CODE-005")
@pytest.mark.parametrize(
    "sql",
    [
        'SELECT *\nFROM {input}\nWHERE "A" = 1',
        'select "a", sum("b") as "n" from {input} group by "a";',
        "SELECT '{input}' FROM {input} -- {input} in a comment",
    ],
)
def test_text_the_engine_parses_is_accepted(sql: str) -> None:
    check_engine_parses(sql, INPUTS)


@pytest.mark.req("FR-CODE-006")
@pytest.mark.parametrize(
    ("sql", "reason"),
    [
        ('SELECT *\nFROM {input}\nWHERE "A" IN (2, , 6)', "sql_syntax"),
        ("SELECT * FROM {input} WHERE", "sql_syntax"),
        ('SELECT * FROM {input} WHERE "a" = 1 b', "sql_syntax"),
        ("SELECT * FROM {input}; SELECT 2", "sql_multiple_statements"),
        ("DELETE FROM {input}", "sql_not_a_select"),
        ("SELECT * FROM {other}", "sql_unknown_input"),
        ("SELECT * FROM {input} WHERE a = '‮'", "sql_forbidden_characters"),
        ("SELECT 1" + " " * 100_001, "sql_too_large"),
    ],
)
def test_text_the_engine_refuses_is_refused_with_a_reason(sql: str, reason: str) -> None:
    with pytest.raises(EngineRejectedError) as raised:
        check_engine_parses(sql, INPUTS)
    assert raised.value.reason == reason


@pytest.mark.req("FR-CODE-006")
def test_the_text_is_parsed_and_never_run() -> None:
    """A statement that would read a file or change the engine is only parsed: nothing happens,
    and the gate's connection cannot read a file in any case."""
    check_engine_parses("SELECT * FROM read_csv('/etc/passwd')", INPUTS)
    with pytest.raises(EngineRejectedError):
        check_engine_parses("SET lock_configuration=false", INPUTS)
    with pytest.raises(EngineRejectedError):
        check_engine_parses("COPY (SELECT 1) TO '/tmp/should-not-exist.csv'", INPUTS)
