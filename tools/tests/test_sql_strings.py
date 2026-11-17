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
        (
            "def find(value: str):\n"
            '    execute(text("SELECT 1 WHERE a = \'" + value.lower() + "\'"))',
            [2],
        ),
        ("def find(value: str):\n    execute(text('SELECT 1 WHERE a = ' + value.upper()))", [2]),
        ("sep = ''\nexecute(text(sep.join(['SELECT 1 WHERE a = ', value])))", [2]),
        ("from x import BASE\nexecute(text(BASE.join([value])))", [2]),
        (
            'class Repository:\n    def where(self, v):\n        return "a = \'" + v + "\'"\n'
            "    def find(self, v):\n        execute(text('SELECT 1 WHERE ' + self.where(v)))",
            [5],
        ),
        (
            "def ok():\n"
            "    sql = 'SELECT 1'\n"
            "def bad(value):\n"
            "    sql, params = (BASE + value, None)\n"
            "    execute(text(sql))",
            [5],
        ),
        (
            "def ok():\n"
            "    sql = 'SELECT 1'\n"
            "def bad(value):\n"
            "    if (sql := BASE + value):\n"
            "        execute(text(sql))",
            [5],
        ),
        (
            "sql = 'SELECT 1'\n"
            "def bad(values):\n"
            "    [execute(text(sql)) for sql in [BASE + v for v in values]]",
            [3],
        ),
        (
            "sql = 'SELECT 1'\n"
            "def bad(value):\n"
            "    with open(value) as sql:\n"
            "        execute(text(sql))",
            [4],
        ),
        ("def ok():\n    sql = 'SELECT 1'\ndef bad(sql):\n    execute(text(sql))", [4]),
        ("BASE = 'SELECT 1 WHERE a = '\nexec_driver_sql(statement=BASE + value)", [2]),
        ("BASE = 'SELECT 1 WHERE a = '\nexecute(text(text=BASE + value))", [2]),
        ("import queries\nexec_driver_sql(queries.select(value))", [2]),
        ("import queries\nexecute(text(queries.where(value)))", [2]),
        ("import queries\nexecute(queries.select(value))", [2]),
        (
            "import sqlalchemy as sa\nBASE = 'SELECT 1 WHERE a = '\n"
            "execute(text(sa.sql.expression.TextClause(BASE + value)))",
            [3],
        ),
        ("func = BASE + value\nexec_driver_sql(func.strip())", [2]),
        ("sql = 'SELECT 1'\nrun = lambda sql: execute(text(sql))", [2]),
        ("execute(select(t).where(column(f\"a = '{v}'\", is_literal=True)))", [1]),
        ("def find(stmt: str):\n    stmt = stmt.limit(1)\n    return execute(stmt)", [3]),
        (
            "from sqlalchemy import text as sql_text\nfrom datalab_api.db import tables\n"
            "stmt = select(tables.user).where(sql_text(BASE + value))\nexecute(stmt)",
            [3],
        ),
        (
            "from sqlalchemy import literal_column as lc\nfrom datalab_api.db import tables\n"
            "execute(select(tables.user).where(lc(BASE + value)))",
            [3],
        ),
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
        "import sqlalchemy as sa\nexecute(sa.text('SELECT 1'))",
        "execute(select(t).execution_options(stream_results=True))",
        "from datalab_api.db.tables import group, user\n"
        "execute(group.insert().from_select(['name'], select(user.c.email)))",
        "from sqlalchemy import func\nfrom datalab_api.db import tables\n"
        "execute(select(func.lower(tables.user.c.email)).where(tables.user.c.id == value))",
        "from datalab_api.db import tables\nexecute(tables.group.insert().values(name=value))",
        "def statement():\n    return select(t)\nexecute(statement().where(t.c.a == value))",
        (
            "from datalab_api.db import tables\n"
            "def find(identifier):\n"
            "    stmt = select(tables.user).where(tables.user.c.id == identifier)\n"
            "    if identifier is None:\n"
            "        stmt = stmt.limit(1)\n"
            "    return execute(stmt)"
        ),
        "execute(text('SELECT 1' if flag else 'SELECT 2'))",
        "execute(select(t).where(column('a', is_literal=False) == value))",
        "def g(conn, stmt: Select[tuple[int]]):\n    conn.execute(stmt)",
        (
            "from datalab_api.db import tables\n"
            "def page(stmt: Select[Any], n: int) -> Select[Any]:\n    return stmt.limit(n)\n"
            "execute(page(select(tables.user), 10))"
        ),
    ],
)
def test_bound_parameters_and_quoted_identifiers_are_accepted(source: str) -> None:
    assert lines(source) == []
