# SPDX-License-Identifier: AGPL-3.0-or-later
"""Connections to real PostgreSQL, MariaDB (MySQL) and SQL Server, in containers (WP-M2-04;
FR-PREP-004 to -008; NFR-SEC-022).

Each server has a certificate for `db.source.test` from an authority made for the run, and is
reached through the API by that name, which the guard resolves to the container's address. These
tests need Docker and the three images; the nightly runs them, a developer can run one database
with `-k postgres`. See source_databases.py.
"""

import ipaddress
import json
import logging
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from datalab_api.db import tables
from datalab_common import egress
from sqlalchemy import select

from . import source_databases as sd
from .conftest import ApiSite

pytestmark = pytest.mark.anyio
COLLECTION = "/api/v1/connections"
WRONG_NAME = "wrong.source.test"
# What each database calls the schema that holds the seeded tables.
SCHEMAS = {"postgres": "sales", "mysql": "crm", "sqlserver": "sales"}


@pytest.fixture(scope="session")
def authority(tmp_path_factory: pytest.TempPathFactory) -> sd.Authority:
    return sd.make_authority(tmp_path_factory.mktemp("authority"))


@pytest.fixture(scope="session")
def postgres_source(authority: sd.Authority) -> Iterator[sd.Source]:
    yield from sd.start("postgres", authority)


@pytest.fixture(scope="session")
def mysql_source(authority: sd.Authority) -> Iterator[sd.Source]:
    yield from sd.start("mysql", authority)


@pytest.fixture(scope="session")
def sqlserver_source(authority: sd.Authority) -> Iterator[sd.Source]:
    yield from sd.start("sqlserver", authority)


@pytest.fixture(params=["postgres", "mysql", "sqlserver"])
def source(request: pytest.FixtureRequest) -> sd.Source:
    found: sd.Source = request.getfixturevalue(f"{request.param}_source")
    return found


class Real:
    """The API, with the three real connectors, a workspace that `ada` administers, and a guard
    that resolves the names of the source to the container's address."""

    def __init__(self, api: ApiSite, source: sd.Source, authority: sd.Authority) -> None:
        self.api = api
        self.source = source
        self.authority = authority
        self.workspace_id = ""

    async def open(self) -> None:
        app: Any = self.api.transport.app
        address = ipaddress.ip_address(self.source.address)
        # The listed port, and one where nothing listens.
        app.state.egress_operator = tuple(
            egress.Destination("data_source", name, frozenset({self.source.port, 1}))
            for name in (sd.SERVER_NAME, WRONG_NAME)
        )

        async def resolver(name: str, port: int) -> list[egress.Address]:
            return [address]

        app.state.egress_guard = lambda allowed: egress.Guard(
            allowed, resolver=resolver, container_networks=()
        )
        await self.api.person("ada", platform_admin=True)
        async with await self.api.session("ada") as ada:
            made = await ada.post("/api/v1/workspaces", json={"name": "Sources"})
            self.workspace_id = made.json()["id"]

    def body(self, **settings: Any) -> dict[str, Any]:
        source = self.source
        merged: dict[str, Any] = {
            "host": sd.SERVER_NAME,
            "port": source.port,
            "database": source.database,
            "tls": {"verify": True, "ca_certificate": source.ca_pem},
        }
        merged.update(settings)
        return {
            "workspace_id": self.workspace_id,
            "connection_type": source.kind,
            "settings": merged,
            "credentials": {"user": source.user, "password": source.password},
        }

    async def audit(self, event: str) -> list[Any]:
        async with self.api.database.transaction() as connection:
            query = select(tables.audit_event).where(tables.audit_event.c.event == event)
            return list((await connection.execute(query.order_by(tables.audit_event.c.seq))).all())


@pytest.fixture
async def real(api_site: ApiSite, source: sd.Source, authority: sd.Authority) -> Real:
    opened = Real(api_site, source, authority)
    await opened.open()
    return opened


@pytest.mark.req("FR-PREP-004")
@pytest.mark.req("FR-PREP-005")
@pytest.mark.req("FR-PREP-007")
@pytest.mark.req("FR-PREP-008")
async def test_a_connection_is_created_tested_browsed_and_previewed(real: Real) -> None:
    schema = SCHEMAS[real.source.kind]
    async with await real.api.session("ada") as ada:
        tested = await ada.post(f"{COLLECTION}/test", json=real.body())
        assert tested.json()["ok"] is True, tested.text
        assert tested.json()["table_count"] == 2
        made = await ada.post(COLLECTION, json={**real.body(), "name": "Orders source"})
        assert made.status_code == 201, made.text
        base = f"{COLLECTION}/{made.json()['id']}"
        saved = await ada.post(f"{base}/test")
        listed = await ada.get(f"{base}/schemas")
        found = await ada.get(f"{base}/tables", params={"schema": schema})
        columns = await ada.get(f"{base}/tables/orders/columns", params={"schema": schema})
        preview = await ada.get(f"{base}/tables/orders/preview", params={"schema": schema})
        view = await ada.get(f"{base}/tables/large_orders/preview", params={"schema": schema})
        missing = await ada.get(f"{base}/tables/nothing/columns", params={"schema": schema})
    assert saved.json()["ok"] is True
    assert schema in [item["name"] for item in listed.json()["items"]]
    assert found.json()["items"] == [
        {"name": "large_orders", "kind": "view"},
        {"name": "orders", "kind": "table"},
    ]
    assert [c["name"] for c in columns.json()["items"]] == [
        "id",
        "customer",
        "amount",
        "placed",
        "note",
    ]
    assert [c["nullable"] for c in columns.json()["items"]] == [False, False, False, True, True]
    body = preview.json()
    assert [c["name"] for c in body["columns"]] == ["id", "customer", "amount", "placed", "note"]
    # Exact: a decimal is its text, a date is ISO, a null is null. python-tds hands over a decimal
    # without its trailing zeros (1250.1), the same number: its text is compared as a number.
    amounts = [Decimal(row[2]) for row in body["rows"]]
    assert amounts == [Decimal("1250.10"), Decimal("310.50"), Decimal("0.07")]
    assert [[row[0], row[1], *row[3:]] for row in body["rows"]] == [
        [1, "Acme", "2024-01-03", None],
        [2, "Globex", "2024-01-04", "rush"],
        [3, "Initech", "2024-02-01", None],
    ]
    if real.source.kind != "sqlserver":
        assert [row[2] for row in body["rows"]] == ["1250.10", "310.50", "0.07"]
    assert [row[0] for row in view.json()["rows"]] == [1]
    assert missing.status_code == 404


@pytest.mark.req("FR-PREP-007")
async def test_the_preview_is_limited(real: Real) -> None:
    schema = SCHEMAS[real.source.kind]
    async with await real.api.session("ada") as ada:
        made = await ada.post(COLLECTION, json={**real.body(), "name": "Limited"})
        preview = await ada.get(
            f"{COLLECTION}/{made.json()['id']}/tables/orders/preview",
            params={"schema": schema, "limit": 2},
        )
    assert [row[0] for row in preview.json()["rows"]] == [1, 2]


@pytest.mark.req("FR-PREP-005")
async def test_a_wrong_password_fails_the_test_with_the_drivers_message_and_saves_nothing(
    real: Real,
) -> None:
    wrong = {"user": real.source.user, "password": "not-the-password-1"}
    async with await real.api.session("ada") as ada:
        tested = await ada.post(f"{COLLECTION}/test", json={**real.body(), "credentials": wrong})
        created = await ada.post(
            COLLECTION, json={**real.body(), "credentials": wrong, "name": "Refused"}
        )
    assert tested.status_code == 200
    assert tested.json()["ok"] is False
    assert tested.json()["code"] == "authentication_failed"
    assert tested.json()["message"]
    assert "not-the-password-1" not in tested.text
    assert real.source.password not in tested.text
    assert created.status_code == 422
    async with real.api.database.transaction() as connection:
        assert (await connection.execute(select(tables.connection))).all() == []
        found = await connection.execute(
            select(tables.object_.c.id).where(tables.object_.c.type == "connection")
        )
        assert found.all() == []


@pytest.mark.req("FR-PREP-005")
async def test_a_host_that_does_not_answer_fails_the_test_with_the_drivers_message(
    real: Real,
) -> None:
    async with await real.api.session("ada") as ada:
        tested = await ada.post(f"{COLLECTION}/test", json=real.body(port=1))
    assert tested.json()["ok"] is False
    assert tested.json()["code"] in {"unreachable", "timeout"}
    assert tested.json()["message"]


@pytest.mark.req("FR-PREP-008")
async def test_the_certificate_of_a_private_authority_is_trusted_only_when_given(
    real: Real, tmp_path: Path
) -> None:
    other = sd.other_authority_pem(tmp_path)
    async with await real.api.session("ada") as ada:
        system = await ada.post(
            f"{COLLECTION}/test", json=real.body(tls={"verify": True, "ca_certificate": None})
        )
        wrong_authority = await ada.post(
            f"{COLLECTION}/test", json=real.body(tls={"verify": True, "ca_certificate": other})
        )
        wrong_name = await ada.post(f"{COLLECTION}/test", json=real.body(host=WRONG_NAME))
        unchecked = await ada.post(
            f"{COLLECTION}/test", json=real.body(tls={"verify": False}, host=WRONG_NAME)
        )
    # Verification failures are reported, with the driver's own words about the certificate.
    for refused in (system, wrong_authority, wrong_name):
        assert refused.json()["ok"] is False, refused.text
        assert refused.json()["code"] == "tls_failed"
        assert refused.json()["message"]
    # Turned off by the connection's own choice: it connects.
    assert unchecked.json()["ok"] is True, unchecked.text


@pytest.mark.req("FR-PREP-008")
async def test_turning_verification_off_is_audited_when_the_connection_is_saved(
    real: Real,
) -> None:
    async with await real.api.session("ada") as ada:
        made = await ada.post(
            COLLECTION,
            json={**real.body(tls={"verify": False}), "name": "Unchecked"},
        )
    assert made.status_code == 201, made.text
    [event] = await real.audit("connection.tls_verification_disabled")
    assert event.details == {"connection_type": real.source.kind}
    assert str(event.object_id) == made.json()["id"]


@pytest.mark.req("FR-PREP-006")
@pytest.mark.req("NFR-SEC-022")
async def test_no_response_log_or_audit_entry_of_a_real_connection_holds_the_credentials(
    real: Real, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    schema = SCHEMAS[real.source.kind]
    seen: list[str] = []
    async with await real.api.session("ada") as ada:
        made = await ada.post(COLLECTION, json={**real.body(), "name": "Quiet"})
        base = f"{COLLECTION}/{made.json()['id']}"
        seen += [made.text, (await ada.get(base)).text, (await ada.post(f"{base}/test")).text]
        seen.append((await ada.get(f"{base}/schemas")).text)
        seen.append(
            (await ada.get(f"{base}/tables/orders/preview", params={"schema": schema})).text
        )
        wrong = {"user": real.source.user, "password": "not-the-password-2"}
        seen.append(
            (await ada.post(f"{COLLECTION}/test", json={**real.body(), "credentials": wrong})).text
        )
    async with real.api.database.transaction() as connection:
        rows = (await connection.execute(select(tables.audit_event))).all()
        stored = (await connection.execute(select(tables.connection))).all()
    seen.append(json.dumps([[str(value) for value in row] for row in rows]))
    seen.append(caplog.text)
    seen.append(
        json.dumps(
            [[str(value) for value in row if not isinstance(value, bytes)] for row in stored]
        )
    )
    everything = "\n".join(seen)
    for credential in (real.source.password, "not-the-password-2", real.source.user):
        assert credential not in everything, "a credential reached a response, a log or the audit"
    assert real.source.password.encode() not in b"".join(
        bytes(row.credentials_enc) for row in stored
    )


@pytest.mark.req("FR-PREP-007")
async def test_a_json_number_of_a_postgres_column_is_previewed_as_the_servers_text(
    api_site: ApiSite, postgres_source: sd.Source, authority: sd.Authority
) -> None:
    sd.docker(
        "exec", postgres_source.container, "psql", "-U", "postgres", "-d", sd.DATABASE,
        "-c", "CREATE TABLE sales.docs (j jsonb); "
        "INSERT INTO sales.docs VALUES ('{\"n\": 12345678901234567.89}'); "
        "GRANT SELECT ON sales.docs TO datalab_reader;",
    )  # fmt: skip
    real = Real(api_site, postgres_source, authority)
    await real.open()
    async with await api_site.session("ada") as ada:
        made = await ada.post(COLLECTION, json={**real.body(), "name": "Docs"})
        preview = await ada.get(
            f"{COLLECTION}/{made.json()['id']}/tables/docs/preview", params={"schema": "sales"}
        )
    assert preview.json()["rows"] == [['{"n": 12345678901234567.89}']]
