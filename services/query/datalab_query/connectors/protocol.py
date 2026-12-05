# SPDX-License-Identifier: AGPL-3.0-or-later
"""The connector protocol (query-engine.md, "Connectors"; FR-PREP-011, NFR-MNT-007).

A connector is one directory of `datalab_query.connectors` whose `__init__.py` defines `CONNECTOR`,
an object that follows `Connector`. The core knows no connector by name: `registry.discover` finds
them. See the README of this package for the contract.

A connector never resolves a name and never decides where it connects: the caller passes the
destination the outgoing guard allowed (`Target.endpoint`, `datalab_common.egress.Checked`), and the
connector connects to that address only (NFR-SEC-022, T-SRC-02).
"""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from typing import Any, ClassVar, Final, Literal, Protocol

import pyarrow as pa  # type: ignore[import-untyped]  # pyarrow ships no type stubs
from datalab_common.config import SecretValue
from datalab_common.egress import Checked

# The longest a connection attempt or a statement may last, and the most a browse or a preview
# returns: the budgets of the connectors (WP-M2-04, "Query timeouts and row limits").
CONNECT_TIMEOUT_SECONDS: Final = 10.0
STATEMENT_TIMEOUT_SECONDS: Final = 30.0
MAX_ROWS: Final = 1000
DEFAULT_ROWS: Final = 100
MAX_LISTED: Final = 5000
MAX_CERTIFICATE_BYTES: Final = 64 * 1024

TableKind = Literal["table", "view"]


class ConnectorError(Exception):
    """A connection or a statement failed. `message` is the driver's own words, with the
    credentials removed (`scrub`); `code` is one of `CODES`."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


CODES: Final = frozenset(
    {"unreachable", "authentication_failed", "tls_failed", "timeout", "failed", "unknown_table"}
)


@dataclass(frozen=True)
class Tls:
    """TLS is always on (secrets-and-crypto.md, "Transport"). `verify` turns off the check of the
    server's certificate and name, an explicit choice that is audited; `ca_certificate` is a PEM
    bundle that replaces the system authorities for this connection."""

    verify: bool = True
    ca_certificate: str | None = None


@dataclass(frozen=True)
class Settings:
    host: str
    port: int
    database: str
    tls: Tls = field(default_factory=Tls)


@dataclass(frozen=True)
class Credentials:
    """The user and password of a connection. They print as a marker (`SecretValue`)."""

    user: SecretValue
    password: SecretValue

    def __repr__(self) -> str:
        return "Credentials('[redacted]')"


@dataclass(frozen=True)
class Target:
    """What a connector needs to open one connection: the settings, the credentials, and the
    destination the guard allowed."""

    settings: Settings
    credentials: Credentials
    endpoint: Checked


@dataclass(frozen=True)
class Capabilities:
    """The SQL dialect (SQLGlot's name) and what the source can run (query-engine.md,
    "Pushdown")."""

    dialect: str
    pushdown: frozenset[str]


@dataclass(frozen=True)
class TestResult:
    __test__ = False  # not a pytest class

    latency_ms: int
    table_count: int


@dataclass(frozen=True)
class TableRef:
    schema: str
    name: str


@dataclass(frozen=True)
class Table:
    name: str
    kind: TableKind


@dataclass(frozen=True)
class Column:
    name: str
    type: str
    nullable: bool
    position: int


@dataclass(frozen=True)
class Description:
    """What `describe` found: the schemas, or the tables of a schema, or the columns of a table."""

    schemas: tuple[str, ...] | None = None
    tables: tuple[Table, ...] | None = None
    columns: tuple[Column, ...] | None = None


class Connector(Protocol):
    """What a connector implements. The methods are blocking (the drivers are); the API service
    runs them in a worker thread."""

    type_id: ClassVar[str]
    display_name: ClassVar[str]

    def config_schema(self) -> dict[str, Any]:
        """The JSON Schema of the connection's settings, for `GET /connector-types`."""
        ...

    def capabilities(self) -> Capabilities: ...

    def test(self, target: Target) -> TestResult:
        """Connect, run one statement, count the tables visible; ConnectorError otherwise."""
        ...

    def describe(
        self, target: Target, *, schema: str | None = None, table: str | None = None
    ) -> Description:
        """The schemas of the source; of `schema`, its tables and views; with `table` too, its
        columns."""
        ...

    def read(
        self, target: Target, table: TableRef, columns: Sequence[str], limit: int
    ) -> Iterator[pa.RecordBatch]:
        """At most `limit` rows (and never more than MAX_ROWS) of `columns` of a table or view
        that `describe` listed, as Arrow record batches."""
        ...


def scrub(message: str, credentials: Credentials) -> str:
    """`message` without the user, the password or any other part of the credentials: a driver may
    repeat what it was given."""
    found = message
    for secret in (credentials.password.reveal(), credentials.user.reveal()):
        if len(secret) >= 1:
            found = found.replace(secret, "[redacted]")
    return found[:500]
