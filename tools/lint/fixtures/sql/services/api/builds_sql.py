# SPDX-License-Identifier: AGPL-3.0-or-later
# Breaks the SQL rule on purpose (tools/lint/selftest.py).
from sqlalchemy import text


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


def passed_to_execute(connection, clause):
    return connection.execute(f"name = {clause}")
