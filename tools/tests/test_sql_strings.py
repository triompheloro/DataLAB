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
        'query = "WITH x AS (SELECT {}) SELECT 1".format(value)',
        'execute(f"a = {value}")',
        'cursor.fetchrow("SELECT " + column)',
        'execute(text(f"SELECT {quote_identifier(table)} WHERE a = {value}"))',
        "query = 'DROP TABLE ' + name + ' CASCADE'",
        "clause = \"a = '%s'\" % value\nbase = 'SELECT 1 WHERE '\nexecute(text(base + clause))",
        "where = f\"name = '{value}'\"\nexecute(text(base + where))",
        "select(t).where(literal_column(f\"name = '{value}'\"))",
        "execute(text(template.format(value)))",
        "execute(text(' '.join(parts)))",
        "def run(statement: str):\n    execute(text(statement))",
        "def run(statement):\n    execute(text(statement))",
        "sql = 'SELECT 1'\nsql += value\nexecute(text(sql))",
        "execute(self.query)",
        "for statement in statements:\n    execute(text(statement))",
        "for statement in ('SELECT 1', f'SELECT {value}'):\n    execute(text(statement))",
    ],
)
def test_sql_built_from_values_is_reported(source: str) -> None:
    assert lines(source)


@pytest.mark.parametrize(
    "source",
    [
        'execute(text("SELECT * FROM t WHERE a = :a"), {"a": value})',
        'execute(text(f"CREATE SCHEMA {quote_identifier(schema)}"))',
        'execute(text(f"DROP SCHEMA {datalab_common.sql.quote_identifier(name)} CASCADE"))',
        'message = f"Selected {count} rows"',
        'label = "select " + "all"',
        'check = f"{column} IN ({listed})"',
        "query = text('SELECT 1')\nexecute(query)",
        "SQL = 'SELECT 1'\nexecute(text(SQL))",
        'execute(text("CREATE SCHEMA " + quote_identifier(schema)))',
        "def run(statement: TextClause):\n    execute(statement)",
        'message = f"Set {n} to a whole number"',
        'message = f"Update {name} failed"',
        'client.fetch(f"/api/items/{identifier}")',
        "execute(select(table).where(table.c.name == value))",
        "for statement in ('SELECT 1', 'SELECT 2'):\n    execute(text(statement))",
    ],
)
def test_bound_parameters_and_quoted_identifiers_are_accepted(source: str) -> None:
    assert lines(source) == []
