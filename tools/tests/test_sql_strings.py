# SPDX-License-Identifier: AGPL-3.0-or-later
"""The SQL interpolation lint (WP-M1-04, acceptance criterion 4)."""

import ast

import pytest
import sql_strings

pytestmark = pytest.mark.req("NFR-SEC-008")


def lines(source: str) -> list[int]:
    return list(sql_strings.problems(ast.parse(source)))


@pytest.mark.parametrize(
    ("source", "reported"),
    [
        ('execute(text(f"SELECT * FROM t WHERE a = {value}"))', [1]),
        ("execute(text('SELECT * FROM t WHERE a = ' + value))", [1]),
        ('query = "INSERT INTO t VALUES (%s)" % value', [1]),
        ('query = "WITH x AS (SELECT {}) SELECT 1".format(value)', [1]),
        ('execute(f"a = {value}")', [1]),
        ('execute(text(f"SELECT {quote_identifier(table)} WHERE a = {value}"))', [1]),
        ("query = 'DROP TABLE ' + name + ' CASCADE'", [1]),
        (
            "clause = \"a = '%s'\" % value\nbase = 'SELECT 1 WHERE '\nexecute(text(base + clause))",
            [3],
        ),
        ("where = f\"name = '{value}'\"\nexecute(text(base + where))", [2]),
        ("select(t).where(literal_column(f\"name = '{value}'\"))", [1]),
        ("execute(text(template.format(value)))", [1]),
        ("execute(text(' '.join(parts)))", [1]),
        ("def run(statement: str):\n    execute(text(statement))", [2]),
        ("def run(statement):\n    execute(text(statement))", [2]),
        ("sql = 'SELECT 1'\nsql += value\nexecute(text(sql))", [3]),
        ("execute(self.query)", [1]),
        ("for statement in statements:\n    execute(text(statement))", [2]),
        ("for statement in ('SELECT 1', f'SELECT {value}'):\n    execute(text(statement))", [1, 2]),
        ('execute(text("SELECT * FROM t WHERE a = " + str(value)))', [1]),
        ("execute(text(\"SELECT * FROM t WHERE a = '?'\".replace('?', value)))", [1]),
        (
            'def where(value):\n    return "a = \'" + value + "\'"\n'
            "execute(text('SELECT * FROM t WHERE ' + where(value)))",
            [3],
        ),
        ("def run(sql: str | None):\n    execute(text(sql))", [2]),
        ("def run(sql: Optional[str]):\n    execute(text(sql))", [2]),
        ("def run(sql: Any):\n    execute(text(sql))", [2]),
        ("def run(sql: 'TextClause'):\n    execute(sql)", [2]),
        ('quoted = str(name)\nexecute(text(f"CREATE SCHEMA {quoted}"))', [2]),
    ],
)
def test_sql_built_from_values_is_reported(source: str, reported: list[int]) -> None:
    assert lines(source) == reported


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
        "def run(statement: TextClause | None):\n    execute(statement)",
        "def run(statement: Optional[Select]):\n    execute(statement)",
        'message = f"Set {n} to a whole number"',
        'message = f"Update {name} failed"',
        'client.fetch(f"/api/items/{identifier}")',
        "execute(select(table).where(table.c.name == value))",
        "execute(insert(tables.group).values(name=value))",
        "for statement in ('SELECT 1', 'SELECT 2'):\n    execute(text(statement))",
        "def where():\n    return 'a = :a'\n"
        "execute(text('SELECT * FROM t WHERE ' + where()), {'a': 1})",
        'quoted = quote_identifier(name)\nexecute(text(f"CREATE SCHEMA {quoted}"))',
    ],
)
def test_bound_parameters_and_quoted_identifiers_are_accepted(source: str) -> None:
    assert lines(source) == []
