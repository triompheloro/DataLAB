# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the connectors of SQL databases share: the browse and read logic over a DB-API driver.

A connector subclasses `SqlConnector` and gives the driver's way of connecting and the catalogue
queries of its dialect. The SQL text is in the connector, where the SQL lint sees it: names from
the caller are bound as parameters, and the identifiers a read quotes are the table's own, which
the catalogue confirmed first (NFR-SEC-008).
"""

import time
from abc import ABC, abstractmethod
from collections.abc import Iterator, Sequence
from contextlib import closing
from typing import Any, ClassVar, Final

import pyarrow as pa  # type: ignore[import-untyped]  # pyarrow ships no type stubs

from datalab_query.connectors.protocol import (
    MAX_LISTED,
    MAX_ROWS,
    Capabilities,
    Column,
    ConnectorError,
    Description,
    TableRef,
    Target,
    TestResult,
    scrub,
)
from datalab_query.connectors.protocol import Table as TableEntry

BATCH_ROWS: Final = 1000
Rows = list[Any]


def to_arrow(names: Sequence[str], rows: Sequence[Sequence[Any]]) -> pa.RecordBatch:
    """The rows as one record batch. A column Arrow cannot type from its values (a type the
    driver invented, an integer past 64 bits) is carried as text, exactly as `str` writes it: no
    value is rounded or dropped."""
    arrays = []
    for index in range(len(names)):
        values = [row[index] for row in rows]
        try:
            arrays.append(pa.array(values))
        except pa.ArrowInvalid, pa.ArrowTypeError, pa.ArrowNotImplementedError, OverflowError:
            arrays.append(pa.array([None if v is None else str(v) for v in values], pa.string()))
    return pa.RecordBatch.from_arrays(arrays, names=list(names))


class SqlConnector(ABC):
    type_id: ClassVar[str]
    display_name: ClassVar[str]
    dialect: ClassVar[str]

    # --- what a dialect provides -------------------------------------------------------

    @abstractmethod
    def open(self, target: Target) -> Any:
        """A DB-API connection to `target.endpoint.address`, TLS on, the budgets applied."""

    @abstractmethod
    def classify(self, error: Exception, target: Target) -> ConnectorError:
        """The connector error for a driver's exception."""

    @abstractmethod
    def count(self, cursor: Any) -> int:
        """The number of tables and views visible, system schemas left out."""

    @abstractmethod
    def schemas(self, cursor: Any) -> Rows:
        """Rows of (schema name), system schemas left out."""

    @abstractmethod
    def tables(self, cursor: Any, schema: str) -> Rows:
        """Rows of (name, kind), kind `BASE TABLE` or `VIEW`."""

    @abstractmethod
    def columns(self, cursor: Any, schema: str, table: str) -> Rows:
        """Rows of (name, type, nullable `YES` or `NO`), in the table's order."""

    @abstractmethod
    def rows(self, cursor: Any, table: TableRef, limit: int) -> Any:
        """Run `SELECT *` of the table, limited to `limit` rows; the cursor holds the result."""

    @abstractmethod
    def config_schema(self) -> dict[str, Any]: ...

    def capabilities(self) -> Capabilities:
        return Capabilities(
            dialect=self.dialect, pushdown=frozenset({"filter", "project", "limit"})
        )

    # --- the protocol ------------------------------------------------------------------

    def _run(self, target: Target, work: Any) -> Any:
        started = time.monotonic()
        try:
            with closing(self.open(target)) as connection:
                return work(connection, started)
        except ConnectorError:
            raise
        except Exception as error:  # a driver's failure, told to the user as it is
            raise self.classify(error, target) from None

    def test(self, target: Target) -> TestResult:
        def work(connection: Any, started: float) -> TestResult:
            with closing(connection.cursor()) as cursor:
                found = self.count(cursor)
            return TestResult(int((time.monotonic() - started) * 1000), found)

        result: TestResult = self._run(target, work)
        return result

    def describe(
        self, target: Target, *, schema: str | None = None, table: str | None = None
    ) -> Description:
        def work(connection: Any, _: float) -> Description:
            with closing(connection.cursor()) as cursor:
                if schema is None:
                    return Description(
                        schemas=tuple(str(row[0]) for row in self.schemas(cursor)[:MAX_LISTED])
                    )
                if table is None:
                    return Description(
                        tables=tuple(
                            TableEntry(str(row[0]), "view" if str(row[1]) == "VIEW" else "table")
                            for row in self.tables(cursor, schema)[:MAX_LISTED]
                        )
                    )
                found = self.columns(cursor, schema, table)
                if not found:
                    raise ConnectorError("unknown_table", "the table or view was not found")
                return Description(
                    columns=tuple(
                        Column(str(row[0]), str(row[1]), str(row[2]) == "YES", position)
                        for position, row in enumerate(found[:MAX_LISTED], start=1)
                    )
                )

        result: Description = self._run(target, work)
        return result

    def read(
        self, target: Target, table: TableRef, columns: Sequence[str], limit: int
    ) -> Iterator[pa.RecordBatch]:
        wanted = min(max(limit, 0), MAX_ROWS)

        def work(connection: Any, _: float) -> list[pa.RecordBatch]:
            with closing(connection.cursor()) as cursor:
                known = [str(row[0]) for row in self.columns(cursor, table.schema, table.name)]
                if not known:
                    raise ConnectorError("unknown_table", "the table or view was not found")
                chosen = list(columns) or known
                if any(name not in known for name in chosen):
                    raise ConnectorError("unknown_table", "a column was not found")
                self.rows(cursor, table, wanted)
                positions = [known.index(name) for name in chosen]
                batches = []
                while fetched := cursor.fetchmany(BATCH_ROWS):
                    batches.append(
                        to_arrow(chosen, [[row[at] for at in positions] for row in fetched])
                    )
                return batches or [to_arrow(chosen, [])]

        return iter(self._run(target, work))

    def failed(self, error: Exception, target: Target, code: str = "failed") -> ConnectorError:
        return ConnectorError(code, scrub(str(error), target.credentials))
