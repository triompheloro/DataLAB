# SPDX-License-Identifier: AGPL-3.0-or-later
"""The MySQL and MariaDB connector (FR-PREP-004), over the pure-Python driver PyMySQL (MIT).

The driver is given the address the guard checked; TLS names the server by its own name
(`tls.NamedContext`).
"""

from typing import Any, ClassVar, Final

import pymysql  # type: ignore[import-untyped]  # the driver ships no types

from datalab_query.connectors import errors, tls
from datalab_query.connectors.protocol import (
    CONNECT_TIMEOUT_SECONDS,
    MAX_LISTED,
    STATEMENT_TIMEOUT_SECONDS,
    ConnectorError,
    TableRef,
    Target,
)
from datalab_query.connectors.sqlbase import Rows, SqlConnector

ACCESS_DENIED: Final = 1045


def quote_identifier(name: str) -> str:
    """`name` as a quoted MySQL identifier (backticks, doubled inside)."""
    if not name or len(name) > 64 or any(ord(c) < 32 or c == "\x7f" for c in name):
        raise ValueError("an identifier is 1 to 64 characters without control characters")
    return "`" + name.replace("`", "``") + "`"


class MysqlConnector(SqlConnector):
    type_id: ClassVar[str] = "mysql"
    display_name: ClassVar[str] = "MySQL / MariaDB"
    dialect: ClassVar[str] = "mysql"

    def count(self, cursor: Any) -> int:
        cursor.execute(
            "SELECT count(*) FROM information_schema.tables WHERE table_schema NOT IN "
            "('information_schema', 'mysql', 'performance_schema', 'sys') "
            "AND table_type IN ('BASE TABLE', 'VIEW')"
        )
        return int(cursor.fetchone()[0])

    def schemas(self, cursor: Any) -> Rows:
        cursor.execute(
            "SELECT schema_name FROM information_schema.schemata WHERE schema_name NOT IN "
            "('information_schema', 'mysql', 'performance_schema', 'sys') ORDER BY schema_name"
        )
        return list(cursor.fetchmany(MAX_LISTED + 1))

    def tables(self, cursor: Any, schema: str) -> Rows:
        cursor.execute(
            "SELECT table_name, table_type FROM information_schema.tables "
            "WHERE table_schema = %s AND table_type IN ('BASE TABLE', 'VIEW') "
            "ORDER BY table_name",
            (schema,),
        )
        return list(cursor.fetchmany(MAX_LISTED + 1))

    def columns(self, cursor: Any, schema: str, table: str) -> Rows:
        cursor.execute(
            "SELECT column_name, column_type, is_nullable FROM information_schema.columns "
            "WHERE table_schema = %s AND table_name = %s ORDER BY ordinal_position",
            (schema, table),
        )
        return list(cursor.fetchmany(MAX_LISTED + 1))

    def rows(self, cursor: Any, table: TableRef, limit: int) -> None:
        source = quote_identifier(table.schema) + "." + quote_identifier(table.name)
        cursor.execute("SELECT * FROM " + source + " LIMIT %s", (limit,))  # noqa: S608 - quoted

    def config_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "host": {"type": "string"},
                "port": {"type": "integer", "default": 3306},
                "database": {"type": "string"},
            },
            "required": ["host", "port", "database"],
        }

    def open(self, target: Target) -> Any:
        settings = target.settings
        return pymysql.connect(
            user=target.credentials.user.reveal(),
            password=target.credentials.password.reveal(),
            host=str(target.endpoint.address),
            port=target.endpoint.port,
            database=settings.database,
            ssl=tls.context(settings.tls, target.endpoint.host),
            connect_timeout=int(CONNECT_TIMEOUT_SECONDS),
            read_timeout=int(STATEMENT_TIMEOUT_SECONDS),
            write_timeout=int(STATEMENT_TIMEOUT_SECONDS),
            charset="utf8mb4",
            init_command="SET SESSION TRANSACTION READ ONLY",
            local_infile=False,
        )

    def classify(self, error: Exception, target: Target) -> ConnectorError:
        code = errors.network_code(error)
        message = str(error.args[1]) if len(error.args) > 1 else str(error)
        if code is None and isinstance(error, pymysql.err.Error):
            number = error.args[0] if error.args and isinstance(error.args[0], int) else 0
            if number == ACCESS_DENIED:
                code = "authentication_failed"
            elif errors.mentions_tls(message):
                code = "tls_failed"
            elif isinstance(error, pymysql.err.OperationalError) and number >= 2000:
                code = "unreachable"
        return self.failed(Exception(message), target, code or "failed")


CONNECTOR: Final = MysqlConnector()
