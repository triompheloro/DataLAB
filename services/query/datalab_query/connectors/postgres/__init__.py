# SPDX-License-Identifier: AGPL-3.0-or-later
"""The PostgreSQL connector (FR-PREP-004), over the pure-Python driver pg8000 (BSD-3-Clause).

The driver is given the address the guard checked; TLS names the server by its own name
(`tls.NamedContext`).
"""

from typing import Any, ClassVar, Final

import pg8000.dbapi  # type: ignore[import-untyped]  # the driver ships no types
from datalab_common.sql import quote_identifier

from datalab_query.connectors import errors, tls
from datalab_query.connectors.protocol import (
    MAX_LISTED,
    STATEMENT_TIMEOUT_SECONDS,
    ConnectorError,
    TableRef,
    Target,
)
from datalab_query.connectors.sqlbase import Rows, SqlConnector

# json, jsonb, json[] and jsonb[].
JSON_OIDS: Final = (114, 3802, 199, 3807)
AUTHENTICATION: Final = frozenset({"28000", "28P01"})


class PostgresConnector(SqlConnector):
    type_id: ClassVar[str] = "postgres"
    display_name: ClassVar[str] = "PostgreSQL"
    dialect: ClassVar[str] = "postgres"

    def count(self, cursor: Any) -> int:
        cursor.execute(
            "SELECT count(*) FROM information_schema.tables WHERE table_schema NOT IN "
            "('information_schema', 'pg_catalog') AND left(table_schema, 3) <> 'pg_' "
            "AND table_type IN ('BASE TABLE', 'VIEW')"
        )
        return int(cursor.fetchone()[0])

    def schemas(self, cursor: Any) -> Rows:
        cursor.execute(
            "SELECT schema_name FROM information_schema.schemata WHERE schema_name NOT IN "
            "('information_schema', 'pg_catalog') AND left(schema_name, 3) <> 'pg_' "
            "ORDER BY schema_name"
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
            "SELECT column_name, CASE WHEN data_type IN ('USER-DEFINED', 'ARRAY') "
            "THEN udt_name ELSE data_type END, is_nullable FROM information_schema.columns "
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
                "port": {"type": "integer", "default": 5432},
                "database": {"type": "string"},
            },
            "required": ["host", "port", "database"],
        }

    def open(self, target: Target) -> Any:
        settings = target.settings
        connection = pg8000.dbapi.connect(
            user=target.credentials.user.reveal(),
            password=target.credentials.password.reveal(),
            host=str(target.endpoint.address),
            port=target.endpoint.port,
            database=settings.database,
            ssl_context=tls.context(settings.tls, target.endpoint.host),
            timeout=STATEMENT_TIMEOUT_SECONDS,
            startup_params={
                "statement_timeout": str(int(STATEMENT_TIMEOUT_SECONDS * 1000)),
                "default_transaction_read_only": "on",
            },
        )
        # json and jsonb (and their arrays) stay the server's own text: the driver would parse
        # them, and a number such as 12345678901234567.89 would become a float.
        for oid in JSON_OIDS:
            connection.register_in_adapter(oid, str)
        return connection

    def classify(self, error: Exception, target: Target) -> ConnectorError:
        cause = errors.network_code(error)
        message = _message(error)
        if cause is None and isinstance(error, pg8000.dbapi.InterfaceError):
            cause = "tls_failed" if errors.mentions_tls(message) else "unreachable"
        if cause is None and _sqlstate(error) in AUTHENTICATION:
            cause = "authentication_failed"
        return self.failed(Exception(message), target, cause or "failed")


def _fields(error: Exception) -> dict[str, Any]:
    first = error.args[0] if error.args else None
    return first if isinstance(first, dict) else {}


def _sqlstate(error: Exception) -> str:
    return str(_fields(error).get("C", ""))


def _message(error: Exception) -> str:
    return str(_fields(error).get("M") or error)


CONNECTOR: Final = PostgresConnector()
