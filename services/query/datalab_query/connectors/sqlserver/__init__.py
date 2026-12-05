# SPDX-License-Identifier: AGPL-3.0-or-later
"""The SQL Server connector (FR-PREP-004), over the pure-Python driver python-tds (MIT).

The driver is given the address the guard checked. python-tds does its own TLS (through
pyOpenSSL), checks the certificate against a file of authorities and the server's name against
the host it was given; `_tls` makes it name the server by its own name and, when the connection
explicitly turns verification off, accept any certificate.
"""

from typing import Any, ClassVar, Final

import OpenSSL.SSL
import pytds  # type: ignore[import-untyped]  # the driver ships no types

from datalab_query.connectors import errors
from datalab_query.connectors.protocol import (
    CONNECT_TIMEOUT_SECONDS,
    MAX_LISTED,
    STATEMENT_TIMEOUT_SECONDS,
    ConnectorError,
    TableRef,
    Target,
)
from datalab_query.connectors.sqlbase import Rows, SqlConnector
from datalab_query.connectors.sqlserver import _tls


def quote_identifier(name: str) -> str:
    """`name` as a quoted SQL Server identifier (brackets, `]` doubled inside)."""
    if not name or len(name) > 128 or any(ord(c) < 32 or c == "\x7f" for c in name):
        raise ValueError("an identifier is 1 to 128 characters without control characters")
    return "[" + name.replace("]", "]]") + "]"


class SqlServerConnector(SqlConnector):
    type_id: ClassVar[str] = "sqlserver"
    display_name: ClassVar[str] = "Microsoft SQL Server"
    dialect: ClassVar[str] = "tsql"

    def count(self, cursor: Any) -> int:
        cursor.execute(
            "SELECT COUNT(*) FROM INFORMATION_SCHEMA.TABLES "
            "WHERE TABLE_SCHEMA NOT IN ('INFORMATION_SCHEMA', 'sys')"
        )
        return int(cursor.fetchone()[0])

    def schemas(self, cursor: Any) -> Rows:
        cursor.execute(
            "SELECT name FROM sys.schemas WHERE name NOT IN ('INFORMATION_SCHEMA', 'sys', 'guest') "
            "AND LEFT(name, 3) <> 'db_' ORDER BY name"
        )
        return list(cursor.fetchmany(MAX_LISTED + 1))

    def tables(self, cursor: Any, schema: str) -> Rows:
        cursor.execute(
            "SELECT TABLE_NAME, TABLE_TYPE FROM INFORMATION_SCHEMA.TABLES "
            "WHERE TABLE_SCHEMA = %s ORDER BY TABLE_NAME",
            (schema,),
        )
        return list(cursor.fetchmany(MAX_LISTED + 1))

    def columns(self, cursor: Any, schema: str, table: str) -> Rows:
        cursor.execute(
            "SELECT COLUMN_NAME, DATA_TYPE, IS_NULLABLE FROM INFORMATION_SCHEMA.COLUMNS "
            "WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s ORDER BY ORDINAL_POSITION",
            (schema, table),
        )
        return list(cursor.fetchmany(MAX_LISTED + 1))

    def rows(self, cursor: Any, table: TableRef, limit: int) -> None:
        source = quote_identifier(table.schema) + "." + quote_identifier(table.name)
        cursor.execute("SELECT TOP (%s) * FROM " + source, (limit,))  # noqa: S608 - quoted

    def config_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "host": {"type": "string"},
                "port": {"type": "integer", "default": 1433},
                "database": {"type": "string"},
            },
            "required": ["host", "port", "database"],
        }

    def open(self, target: Target) -> Any:
        settings = target.settings
        with _tls.arranged(settings.tls, target.endpoint.host) as authorities:
            return pytds.connect(
                dsn=str(target.endpoint.address),
                port=target.endpoint.port,
                database=settings.database,
                user=target.credentials.user.reveal(),
                password=target.credentials.password.reveal(),
                cafile=authorities,
                validate_host=settings.tls.verify,
                login_timeout=int(CONNECT_TIMEOUT_SECONDS),
                timeout=STATEMENT_TIMEOUT_SECONDS,
                autocommit=False,
                readonly=True,
            )

    def classify(self, error: Exception, target: Target) -> ConnectorError:
        code = errors.network_code(error)
        message = (
            str(error.args[0]) if error.args and isinstance(error.args[0], str) else str(error)
        )
        if not message or message == "()":
            message = type(error).__name__
        if code is None and isinstance(error, OpenSSL.SSL.Error):
            code = "tls_failed"
        if code is None and (
            isinstance(error, pytds.LoginError) or message.lower().startswith("login failed")
        ):
            code = "authentication_failed"
        if code is None and errors.mentions_tls(message):
            code = "tls_failed"
        if code is None and type(error).__name__ == "TimeoutError":
            code = "timeout"
        return self.failed(Exception(message), target, code or "failed")


CONNECTOR: Final = SqlServerConnector()
