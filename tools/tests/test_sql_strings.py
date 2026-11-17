# SPDX-License-Identifier: AGPL-3.0-or-later
"""The SQL interpolation lint (WP-M1-04, acceptance criterion 4)."""

import ast

import pytest
import sql_strings

pytestmark = pytest.mark.req("NFR-SEC-008")


def lines(source: str) -> list[int]:
    return list(sql_strings.problems(ast.parse(source)))


@pytest.mark.parametrize(
    "source",
    [
        'execute(text(f"SELECT * FROM t WHERE a = {value}"))',
        "execute(text('SELECT * FROM t WHERE a = ' + value))",
        'query = "INSERT INTO t VALUES (%s)" % value',
        'query = "with x as (select {}) select 1".format(value)',
        'execute(f"a = {value}")',
        'cursor.fetchrow("SELECT " + column)',
        'execute(text(f"SELECT {quote_identifier(table)} WHERE a = {value}"))',
        "query = 'DROP TABLE ' + name + ' CASCADE'",
    ],
)
def test_sql_built_from_values_is_reported(source: str) -> None:
    assert lines(source) == [1]


@pytest.mark.parametrize(
    "source",
    [
        'execute(text("SELECT * FROM t WHERE a = :a"), {"a": value})',
        'execute(text(f"CREATE SCHEMA {quote_identifier(schema)}"))',
        'execute(text(f"DROP SCHEMA {datalab_common.sql.quote_identifier(name)} CASCADE"))',
        'message = f"Selected {count} rows"',
        'label = "select " + "all"',
        'check = f"{column} IN ({listed})"',
        "execute(query)",
    ],
)
def test_bound_parameters_and_quoted_identifiers_are_accepted(source: str) -> None:
    assert lines(source) == []
