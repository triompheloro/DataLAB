# SPDX-License-Identifier: AGPL-3.0-or-later
# Breaks the SQL rule on purpose (tools/lint/selftest.py).
from sqlalchemy import column, literal_column, select, text


def by_fstring(connection, name):
    return connection.execute(text(f"SELECT * FROM item WHERE name = '{name}'"))


def by_concatenation(connection, name):
    return connection.execute(text("SELECT * FROM item WHERE name = '" + name + "'"))


def by_percent(connection, name):
    query = "DELETE FROM item WHERE name = '%s'" % name
    return connection.exec_driver_sql(query)


def by_format(connection, name):
    query = "UPDATE item SET name = '{}'".format(name)
    return connection.execute(text(query))


def by_two_steps(connection, value):
    clause = "a = '%s'" % value
    base = "SELECT * FROM t WHERE "
    return connection.execute(text(base + clause))


def by_literal_column(table, value):
    return select(table).where(literal_column(f"name = '{value}'"))


def by_parameter(connection, statement: str):
    return connection.execute(text(statement))


def by_str(connection, value):
    return connection.execute(text("SELECT * FROM t WHERE a = " + str(value)))


def by_replace(connection, value):
    return connection.execute(text("SELECT * FROM t WHERE a = '?'".replace("?", value)))


def where(value):
    return "a = '" + value + "'"


def by_helper(connection, value):
    return connection.execute(text("SELECT * FROM t WHERE " + where(value)))


def by_optional(connection, sql: str | None):
    return connection.execute(text(sql))


def by_string_method(connection, value: str):
    return connection.execute(text("SELECT * FROM t WHERE a = '" + value.lower() + "'"))


def by_unpacking(connection, value):
    sql, params = ("SELECT * FROM t WHERE a = " + value, None)
    return connection.execute(text(sql))


def by_keyword(connection, value):
    return connection.exec_driver_sql(statement="SELECT * FROM t WHERE a = " + value)


def by_literal_column(table, value):
    return select(table).where(column(f"a = '{value}'", is_literal=True))


def by_alias(connection, table, value):
    from sqlalchemy import text as sql_text

    return connection.execute(select(table).where(sql_text("a = '" + value + "'")))
