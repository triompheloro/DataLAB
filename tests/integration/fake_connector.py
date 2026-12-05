# SPDX-License-Identifier: AGPL-3.0-or-later
"""A connector that talks to nothing, for the tests of the connection endpoints (WP-M2-04).

It knows one user and one password, answers like a source, keeps the targets it was given, and can
be told to fail the way a driver does: with a message that repeats the credentials it was given.
"""

import time
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from typing import Any, ClassVar

import pyarrow as pa  # type: ignore[import-untyped]  # pyarrow ships no type stubs
from datalab_query.connectors import (
    Capabilities,
    ConnectorError,
    Description,
    Registry,
    Table,
    Target,
    TestResult,
)
from datalab_query.connectors.protocol import Column, TableRef, scrub

USER = "svc_reader"
PASSWORD = "placeholder-pw-7731"


@dataclass
class FakeConnector:
    type_id: ClassVar[str] = "fake"
    display_name: ClassVar[str] = "Fake source"
    calls: list[tuple[str, Target]] = field(default_factory=list)
    delay_seconds: float = 0.0

    def config_schema(self) -> dict[str, Any]:
        return {"type": "object", "properties": {"host": {"type": "string"}}}

    def capabilities(self) -> Capabilities:
        return Capabilities("duckdb", frozenset({"filter"}))

    def _enter(self, kind: str, target: Target) -> None:
        self.calls.append((kind, target))
        time.sleep(self.delay_seconds)
        user, password = target.credentials.user.reveal(), target.credentials.password.reveal()
        if (user, password) != (USER, PASSWORD):
            # Like a driver: the message repeats what it was given.
            raise ConnectorError(
                "authentication_failed",
                scrub(f'password authentication failed for user "{user}" ({password})', target.credentials),
            )

    def test(self, target: Target) -> TestResult:
        self._enter("test", target)
        return TestResult(latency_ms=3, table_count=2)

    def describe(
        self, target: Target, *, schema: str | None = None, table: str | None = None
    ) -> Description:
        self._enter("describe", target)
        if schema is None:
            return Description(schemas=("public", "sales"))
        if table is None:
            return Description(tables=(Table("orders", "table"), Table("large_orders", "view")))
        if table != "orders":
            raise ConnectorError("unknown_table", "the table or view was not found")
        return Description(
            columns=(Column("id", "integer", False, 1), Column("amount", "numeric", False, 2))
        )

    def read(
        self, target: Target, table: TableRef, columns: Sequence[str], limit: int
    ) -> Iterator[pa.RecordBatch]:
        self._enter("read", target)
        if table.name != "orders":
            raise ConnectorError("unknown_table", "the table or view was not found")
        import decimal  # noqa: PLC0415 - only this method needs it

        rows = [(1, decimal.Decimal("1250.10")), (2, decimal.Decimal("0.07")), (3, None)]
        batch = pa.RecordBatch.from_arrays(
            [pa.array([r[0] for r in rows[:limit]]), pa.array([r[1] for r in rows[:limit]])],
            names=["id", "amount"],
        )
        return iter([batch])


def registry_with(fake: FakeConnector) -> Registry:
    found = Registry()
    found.add(fake)  # type: ignore[arg-type]  # the fake follows the protocol structurally
    return found
