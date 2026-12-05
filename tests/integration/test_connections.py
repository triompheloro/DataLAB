# SPDX-License-Identifier: AGPL-3.0-or-later
"""Connections through the API (WP-M2-04; FR-PREP-004 to -009, -011; NFR-SEC-022, NFR-MNT-007).

A fake connector stands for the source, so that the rules of the endpoints (what is stored, who
may use a connection, what the guard allows, what is audited) are tested without a database; the
three real databases are in test_connection_databases.py.
"""

import ipaddress
import json
import logging
import uuid
from typing import Any, Final

import pytest
from datalab_api.db import tables
from datalab_common import egress
from sqlalchemy import insert, select

from .conftest import ApiSite, assert_conforms
from .fake_connector import PHRASE, USER, FakeConnector, registry_with

pytestmark = pytest.mark.anyio
HOST: Final = "db.example.test"
ADDRESS: Final = ipaddress.ip_address("203.0.113.50")
COLLECTION: Final = "/api/v1/connections"
SETTINGS: Final = {"host": HOST, "port": 5432, "database": "other", "tls": {"verify": True}}


class Site:
    """An API with a workspace ("Team": ada administers it, bob and carol edit, dan views), the
    fake connector, and a guard that resolves HOST to a public test address."""

    def __init__(self, api: ApiSite) -> None:
        self.api = api
        self.fake = FakeConnector()
        self.workspace_id = ""
        self.names: dict[str, uuid.UUID] = {}

    async def open(self) -> None:
        api = self.api
        app: Any = api.transport.app
        app.state.connectors = registry_with(self.fake)
        app.state.egress_operator = (
            egress.Destination("data_source", HOST, frozenset({5432})),
            egress.Destination("data_source", "other.example.test", frozenset({5432})),
        )

        async def resolver(name: str, port: int) -> list[egress.Address]:
            return [ADDRESS]

        app.state.egress_guard = lambda allowed: egress.Guard(
            allowed, resolver=resolver, container_networks=()
        )
        await api.person("ada", platform_admin=True)
        async with await api.session("ada") as ada:
            self.workspace_id = (
                await ada.post("/api/v1/workspaces", json={"name": "Team"})
            ).json()["id"]
            for name, role in (("bob", "editor"), ("carol", "editor"), ("dan", "viewer")):
                self.names[name] = await api.person(name)
                await ada.put(
                    f"/api/v1/workspaces/{self.workspace_id}/members/{self.names[name]}",
                    json={"principal_type": "user", "role": role},
                )
        self.names["ada"] = api.users["ada"]
        self.names["eve"] = await api.person("eve")  # outside the workspace

    def body(self, **changes: Any) -> dict[str, Any]:
        found: dict[str, Any] = {
            "workspace_id": self.workspace_id,
            "name": "CRM database",
            "connection_type": "fake",
            "settings": {"host": HOST, "port": 5432, "database": "crm", "tls": {"verify": True}},
            "credentials": {"user": USER, "password": PHRASE},
        }
        found.update(changes)
        return found

    def unsaved(self, **changes: Any) -> dict[str, Any]:
        """The body of a test of a connection that is not saved: no name."""
        found = self.body(**changes)
        del found["name"]
        return found

    async def create(self, who: str = "bob", **changes: Any) -> str:
        async with await self.api.session(who) as client:
            made = await client.post(COLLECTION, json=self.body(**changes))
        assert made.status_code == 201, made.text
        return str(made.json()["id"])

    async def grant(
        self, who: str, scope: uuid.UUID | str | None = None, *, allowed: bool = True
    ) -> None:
        """A `connection.use` grant to a user, for one connection or all (`scope` None)."""
        async with self.api.database.transaction() as connection:
            await connection.execute(
                insert(tables.workspace_permission).values(
                    id=uuid.uuid7(),
                    workspace_id=uuid.UUID(self.workspace_id),
                    principal_type="user",
                    principal_id=self.names[who],
                    capability="connection.use",
                    scope_id=uuid.UUID(str(scope)) if scope else None,
                    allowed=allowed,
                )
            )

    async def audit(self, event: str) -> list[Any]:
        async with self.api.database.transaction() as connection:
            query = select(tables.audit_event).where(tables.audit_event.c.event == event)
            return list((await connection.execute(query.order_by(tables.audit_event.c.seq))).all())

    async def everything_recorded(self) -> str:
        """The text of every audit entry."""
        async with self.api.database.transaction() as connection:
            rows = (await connection.execute(select(tables.audit_event))).all()
        return json.dumps([[str(value) for value in row] for row in rows])


@pytest.fixture
async def site(api_site: ApiSite) -> Site:
    opened = Site(api_site)
    await opened.open()
    return opened


async def stored_rows(site: Site) -> list[Any]:
    async with site.api.database.transaction() as connection:  # the schema owner: every row
        return list((await connection.execute(select(tables.connection))).all())


async def object_count(site: Site) -> int:
    async with site.api.database.transaction() as connection:
        found = await connection.execute(
            select(tables.object_.c.id).where(tables.object_.c.type == "connection")
        )
        return len(found.all())


# --- Criterion 1, 6, 7 of FR-PREP-004 and the plug-in interface -----------------------------


@pytest.mark.req("FR-PREP-011")
@pytest.mark.req("NFR-MNT-007")
async def test_the_connector_types_come_from_the_registry_with_their_schema(site: Site) -> None:
    async with await site.api.session("bob") as bob:
        listed = await bob.get("/api/v1/connector-types")
    assert listed.status_code == 200
    assert_conforms(listed, "GET", "/api/v1/connector-types")
    [item] = listed.json()["items"]
    assert item["id"] == "fake"
    assert item["name"] == "Fake source"
    assert item["config_schema"]["type"] == "object"


@pytest.mark.req("FR-PREP-011")
async def test_the_real_connectors_are_listed_without_registering_anything(
    api_site: ApiSite,
) -> None:
    await api_site.person("ada")
    async with await api_site.session("ada") as ada:
        listed = await ada.get("/api/v1/connector-types")
    assert [item["id"] for item in listed.json()["items"]] == ["mysql", "postgres", "sqlserver"]


@pytest.mark.req("FR-PREP-004")
async def test_an_editor_creates_a_connection_that_is_tested_and_whose_credentials_stay_hidden(
    site: Site,
) -> None:
    async with await site.api.session("bob") as bob:
        made = await bob.post(COLLECTION, json=site.body())
        assert made.status_code == 201, made.text
        assert_conforms(made, "POST", COLLECTION)
        connection_id = made.json()["id"]
        assert made.headers["Location"] == f"{COLLECTION}/{connection_id}"
        read = await bob.get(f"{COLLECTION}/{connection_id}")
        assert_conforms(read, "GET", COLLECTION + "/{connection_id}")
    for shown in (made.json(), read.json()):
        assert shown["connection_type"] == "fake"
        assert shown["settings"]["host"] == HOST
        assert shown["has_credentials"] is True
        assert "credentials" not in shown
    assert USER not in made.text + read.text
    assert PHRASE not in made.text + read.text
    # It was tested before it was saved: the connector saw the credentials and the address.
    [(kind, target)] = site.fake.calls
    assert kind == "test"
    assert target.credentials.password.reveal() == PHRASE
    assert (target.endpoint.host, target.endpoint.address, target.endpoint.port) == (
        HOST,
        ADDRESS,
        5432,
    )


@pytest.mark.req("FR-PREP-006")
async def test_credentials_are_stored_only_encrypted(site: Site) -> None:
    connection_id = await site.create()
    [row] = await stored_rows(site)
    sealed = bytes(row.credentials_enc)
    assert USER.encode() not in sealed
    assert PHRASE.encode() not in sealed
    assert str(row.id) == connection_id
    # Every column the row has, as text: no credential in any of them.
    assert PHRASE not in json.dumps(row.settings)
    assert USER not in json.dumps(row.settings)


@pytest.mark.req("FR-PREP-004")
async def test_the_connection_is_an_object_of_the_catalogue(site: Site) -> None:
    connection_id = await site.create()
    async with await site.api.session("bob") as bob:
        listed = await bob.get(
            "/api/v1/objects", params={"workspace_id": site.workspace_id, "types": "connection"}
        )
    assert [item["id"] for item in listed.json()["items"]] == [connection_id]
    assert listed.json()["items"][0]["type"] == "connection"


@pytest.mark.req("FR-PREP-004")
async def test_the_audit_records_the_creation_with_no_credential_and_no_host(site: Site) -> None:
    await site.create()
    [created] = await site.audit("connection.created")
    assert created.outcome == "success"
    assert created.details == {"connection_type": "fake"}
    assert created.object_type == "connection"
    assert len(await site.audit("object.created")) == 1
    recorded = await site.everything_recorded()
    assert PHRASE not in recorded
    assert USER not in recorded
    assert HOST not in recorded


@pytest.mark.req("FR-PREP-004")
async def test_a_connection_of_an_unknown_type_is_refused(site: Site) -> None:
    async with await site.api.session("bob") as bob:
        refused = await bob.post(COLLECTION, json=site.body(connection_type="oracle"))
    assert refused.status_code == 422
    assert refused.json()["errors"][0]["path"] == "/connection_type"
    assert await object_count(site) == 0


# --- Criterion 2: a failed test saves nothing -----------------------------------------------


@pytest.mark.req("FR-PREP-005")
async def test_a_connection_is_tested_before_saving_and_the_driver_message_is_shown(
    site: Site,
) -> None:
    async with await site.api.session("bob") as bob:
        good = await bob.post(f"{COLLECTION}/test", json=site.unsaved())
        assert good.status_code == 200
        assert_conforms(good, "POST", COLLECTION + "/test")
        assert good.json() == {"ok": True, "latency_ms": 3, "table_count": 2}
        bad = await bob.post(
            f"{COLLECTION}/test",
            json=site.unsaved(credentials={"user": USER, "password": "wrong-pw-1"}),
        )
    assert bad.status_code == 200
    assert bad.json()["ok"] is False
    assert bad.json()["code"] == "authentication_failed"
    assert "password authentication failed" in bad.json()["message"]
    # What the driver repeated of the credentials is removed.
    assert "wrong-pw-1" not in bad.text
    assert USER not in bad.text
    assert await object_count(site) == 0
    assert await stored_rows(site) == []


@pytest.mark.req("FR-PREP-005")
async def test_a_wrong_password_saves_nothing(site: Site) -> None:
    async with await site.api.session("bob") as bob:
        refused = await bob.post(
            COLLECTION, json=site.body(credentials={"user": USER, "password": "wrong-pw-2"})
        )
    assert refused.status_code == 422
    assert refused.json()["errors"] == [
        {
            "path": "/credentials",
            "code": "connection_test_failed",
            "message": refused.json()["errors"][0]["message"],
        }
    ]
    assert "wrong-pw-2" not in refused.text
    assert await object_count(site) == 0
    assert await stored_rows(site) == []
    assert await site.audit("connection.created") == []
    assert await site.audit("object.created") == []


@pytest.mark.req("FR-PREP-005")
async def test_a_connection_that_is_tested_again_after_saving_uses_the_stored_credentials(
    site: Site,
) -> None:
    connection_id = await site.create()
    await site.grant("bob")
    site.fake.calls.clear()
    async with await site.api.session("bob") as bob:
        result = await bob.post(f"{COLLECTION}/{connection_id}/test")
    assert result.json() == {"ok": True, "latency_ms": 3, "table_count": 2}
    assert site.fake.calls[0][1].credentials.password.reveal() == PHRASE


# --- Changing a connection -------------------------------------------------------------------


@pytest.mark.req("FR-PREP-006")
async def test_changing_the_password_tests_and_replaces_it_without_echoing_it(site: Site) -> None:
    connection_id = await site.create()
    await site.grant("bob")
    async with await site.api.session("bob") as bob:
        refused = await bob.patch(
            f"{COLLECTION}/{connection_id}", json={"credentials": {"password": "wrong-pw-3"}}
        )
        assert refused.status_code == 422
        assert "wrong-pw-3" not in refused.text
        # The stored credentials are those they were.
        again = await bob.post(f"{COLLECTION}/{connection_id}/test")
        assert again.json()["ok"] is True
        # Another destination: the stored credentials are not sent there without being given again.
        sent = await bob.patch(f"{COLLECTION}/{connection_id}", json={"settings": SETTINGS})
        assert sent.status_code == 422
        assert sent.json()["errors"][0] == {
            "path": "/credentials",
            "code": "credentials_required",
            "message": sent.json()["errors"][0]["message"],
        }
        assert site.fake.calls[-1][1].settings.database != "other"
        half = await bob.patch(
            f"{COLLECTION}/{connection_id}",
            json={"settings": SETTINGS, "credentials": {"user": USER}},
        )
        assert half.status_code == 422
        moved = await bob.patch(
            f"{COLLECTION}/{connection_id}",
            json={"settings": SETTINGS, "credentials": {"user": USER, "password": PHRASE}},
        )
        renamed = moved
        replaced = await bob.patch(
            f"{COLLECTION}/{connection_id}", json={"credentials": {"password": PHRASE}}
        )
        assert replaced.status_code == 200
    assert renamed.status_code == 200
    assert renamed.json()["settings"]["database"] == "other"
    assert_conforms(renamed, "PATCH", COLLECTION + "/{connection_id}")
    assert PHRASE not in renamed.text
    assert [e.details for e in await site.audit("connection.changed")] == [
        {"connection_type": "fake"}
    ] * 2


@pytest.mark.req("FR-PREP-004")
async def test_a_user_name_can_change_alone_and_the_password_is_kept(site: Site) -> None:
    connection_id = await site.create()
    site.fake.calls.clear()
    async with await site.api.session("bob") as bob:
        changed = await bob.patch(
            f"{COLLECTION}/{connection_id}", json={"credentials": {"user": "other_user"}}
        )
    # The test ran with the new user and the old password, which this source refuses.
    assert changed.status_code == 422
    [(_, target)] = site.fake.calls
    assert target.credentials.user.reveal() == "other_user"
    assert target.credentials.password.reveal() == PHRASE


@pytest.mark.req("FR-PREP-009")
async def test_changing_a_connection_needs_edit_and_a_viewer_is_refused(site: Site) -> None:
    connection_id = await site.create()
    async with await site.api.session("dan") as dan:
        refused = await dan.patch(f"{COLLECTION}/{connection_id}", json={"settings": SETTINGS})
    assert refused.status_code == 403
    async with await site.api.session("eve") as eve:
        hidden = await eve.patch(f"{COLLECTION}/{connection_id}", json={"settings": SETTINGS})
        assert hidden.status_code == 404


# --- Criterion 3: no credential anywhere -----------------------------------------------------


@pytest.mark.req("FR-PREP-006")
async def test_no_response_log_or_audit_entry_holds_a_credential(
    site: Site, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    answers: list[str] = []
    async with await site.api.session("bob") as bob:
        made = await bob.post(COLLECTION, json=site.body())
        connection_id = made.json()["id"]
        answers.append(made.text)
        for path in (
            f"{COLLECTION}/{connection_id}",
            f"{COLLECTION}/{connection_id}/schemas",
            f"{COLLECTION}/{connection_id}/tables?schema=public",
            f"{COLLECTION}/{connection_id}/tables/orders/columns?schema=public",
            f"{COLLECTION}/{connection_id}/tables/orders/preview?schema=public",
        ):
            answers.append((await bob.get(path)).text)
        answers.append((await bob.post(f"{COLLECTION}/{connection_id}/test")).text)
        answers.append(
            (
                await bob.post(
                    f"{COLLECTION}/test",
                    json=site.unsaved(credentials={"user": USER, "password": "wrong-pw-4"}),
                )
            ).text
        )
        answers.append(
            (
                await bob.patch(
                    f"{COLLECTION}/{connection_id}",
                    json={"credentials": {"password": "wrong-pw-5"}},
                )
            ).text
        )
        await bob.post(
            COLLECTION, json=site.body(credentials={"user": USER, "password": "wrong-pw-6"})
        )
    await site.grant("bob")
    planted = [PHRASE, "wrong-pw-4", "wrong-pw-5", "wrong-pw-6", USER]
    everything = (
        "\n".join(answers)
        + await site.everything_recorded()
        + caplog.text
        + json.dumps([[str(a) for a in r.args or ()] for r in caplog.records])
    )
    for credential in planted:
        assert credential not in everything, credential


# --- Criterion 4: connection.use -------------------------------------------------------------


BROWSE: Final = (
    ("POST", "{base}/test"),
    ("GET", "{base}/schemas"),
    ("GET", "{base}/tables?schema=public"),
    ("GET", "{base}/tables/orders/columns?schema=public"),
    ("GET", "{base}/tables/orders/preview?schema=public"),
)


async def call(client: Any, method: str, path: str) -> Any:
    return await client.request(method, path)


@pytest.mark.req("FR-PREP-009")
async def test_without_connection_use_an_editor_cannot_test_browse_or_preview(site: Site) -> None:
    connection_id = await site.create("bob")
    base = f"{COLLECTION}/{connection_id}"
    site.fake.calls.clear()
    async with await site.api.session("carol") as carol:
        for method, template in BROWSE:
            refused = await call(carol, method, template.format(base=base))
            assert refused.status_code == 403, template
        # Seeing the connection is another permission: carol edits in this workspace.
        assert (await carol.get(base)).status_code == 200
    assert site.fake.calls == []
    denied = await site.audit("connection.used")
    assert [e.outcome for e in denied] == ["denied"] * len(BROWSE)
    assert {e.actor_id for e in denied} == {site.names["carol"]}
    assert all(e.details == {} for e in denied)


@pytest.mark.req("FR-PREP-009")
async def test_a_workspace_administrator_may_use_a_connection_by_default(site: Site) -> None:
    connection_id = await site.create("bob")
    async with await site.api.session("ada") as ada:
        for method, template in BROWSE:
            answer = await call(ada, method, template.format(base=f"{COLLECTION}/{connection_id}"))
            assert answer.status_code == 200, (template, answer.text)


@pytest.mark.req("FR-PREP-009")
async def test_a_grant_for_one_connection_does_not_open_another(site: Site) -> None:
    first = await site.create("bob")
    second = await site.create("bob", name="Other")
    await site.grant("carol", first)
    async with await site.api.session("carol") as carol:
        assert (await carol.get(f"{COLLECTION}/{first}/schemas")).status_code == 200
        assert (await carol.get(f"{COLLECTION}/{second}/schemas")).status_code == 403


@pytest.mark.req("FR-PREP-009")
async def test_a_grant_for_every_connection_and_a_refusal_that_wins(site: Site) -> None:
    connection_id = await site.create("bob")
    await site.grant("carol")
    async with await site.api.session("carol") as carol:
        assert (await carol.get(f"{COLLECTION}/{connection_id}/schemas")).status_code == 200
    # A refusal for the administrator himself takes the default away.
    await site.grant("ada", connection_id, allowed=False)
    async with await site.api.session("ada") as ada:
        assert (await ada.get(f"{COLLECTION}/{connection_id}/schemas")).status_code == 403


@pytest.mark.req("FR-PREP-009")
async def test_a_viewer_sees_a_connection_but_cannot_use_it_and_an_outsider_does_not_know_it(
    site: Site,
) -> None:
    connection_id = await site.create("bob")
    async with await site.api.session("dan") as dan:
        assert (await dan.get(f"{COLLECTION}/{connection_id}")).status_code == 200
        assert (await dan.get(f"{COLLECTION}/{connection_id}/schemas")).status_code == 403
    async with await site.api.session("eve") as eve:
        for method, template in BROWSE:
            hidden = await call(eve, method, template.format(base=f"{COLLECTION}/{connection_id}"))
            assert hidden.status_code == 404
        assert (await eve.get(f"{COLLECTION}/{connection_id}")).status_code == 404
    # Not knowing it is not a refusal to audit with its workspace.
    unknown = [e for e in await site.audit("connection.used") if e.actor_id == site.names["eve"]]
    assert unknown
    assert all(e.workspace_id is None for e in unknown)


@pytest.mark.req("FR-PREP-009")
async def test_a_viewer_with_the_capability_may_use_a_connection_she_can_view(site: Site) -> None:
    connection_id = await site.create("bob")
    await site.grant("dan", connection_id)
    async with await site.api.session("dan") as dan:
        assert (await dan.get(f"{COLLECTION}/{connection_id}/schemas")).status_code == 200


@pytest.mark.req("FR-PREP-009")
async def test_a_grant_on_a_dataset_gives_no_access_to_the_connection_it_is_built_on(
    site: Site,
) -> None:
    """Visibility of a connection is its own: someone who may open a dataset of the workspace, and
    nothing else, does not know the connection."""
    connection_id = await site.create("bob")
    dataset_id = uuid.uuid7()
    async with site.api.database.transaction() as connection:
        await connection.execute(
            insert(tables.object_).values(
                id=dataset_id,
                workspace_id=uuid.UUID(site.workspace_id),
                type="dataset",
                name="Orders",
                owner_id=site.names["bob"],
            )
        )
        await connection.execute(insert(tables.dataset).values(id=dataset_id))
        await connection.execute(
            insert(tables.permission).values(
                id=uuid.uuid7(),
                workspace_id=uuid.UUID(site.workspace_id),
                target_id=dataset_id,
                target_type="object",
                principal_id=site.names["eve"],
                principal_type="user",
                level="view",
            )
        )
    async with await site.api.session("eve") as eve:
        assert (await eve.get(f"/api/v1/objects/{dataset_id}")).status_code == 200
        assert (await eve.get(f"{COLLECTION}/{connection_id}")).status_code == 404
        assert (await eve.get(f"{COLLECTION}/{connection_id}/schemas")).status_code == 404


# --- Browsing and previewing -----------------------------------------------------------------


@pytest.mark.req("FR-PREP-007")
async def test_the_schemas_tables_columns_and_first_rows_are_browsed(site: Site) -> None:
    connection_id = await site.create("bob")
    await site.grant("bob")
    base = f"{COLLECTION}/{connection_id}"
    async with await site.api.session("bob") as bob:
        schemas = await bob.get(f"{base}/schemas")
        tables_ = await bob.get(f"{base}/tables", params={"schema": "sales"})
        columns = await bob.get(f"{base}/tables/orders/columns", params={"schema": "sales"})
        preview = await bob.get(f"{base}/tables/orders/preview", params={"schema": "sales"})
        limited = await bob.get(
            f"{base}/tables/orders/preview", params={"schema": "sales", "limit": 2}
        )
        missing = await bob.get(f"{base}/tables/none/columns", params={"schema": "sales"})
        no_schema = await bob.get(f"{base}/tables")
        too_many = await bob.get(
            f"{base}/tables/orders/preview", params={"schema": "sales", "limit": 100000}
        )
    assert_conforms(schemas, "GET", COLLECTION + "/{connection_id}/schemas")
    assert [item["name"] for item in schemas.json()["items"]] == ["public", "sales"]
    assert_conforms(tables_, "GET", COLLECTION + "/{connection_id}/tables")
    assert tables_.json()["items"] == [
        {"name": "orders", "kind": "table"},
        {"name": "large_orders", "kind": "view"},
    ]
    assert_conforms(columns, "GET", COLLECTION + "/{connection_id}/tables/{name}/columns")
    assert columns.json()["items"][0] == {
        "name": "id",
        "type": "integer",
        "nullable": False,
        "position": 1,
    }
    assert_conforms(preview, "GET", COLLECTION + "/{connection_id}/tables/{name}/preview")
    body = preview.json()
    assert [c["name"] for c in body["columns"]] == ["id", "amount"]
    # A decimal is given as the exact text it is, never a rounded number.
    assert body["rows"] == [[1, "1250.10"], [2, "0.07"], [3, None]]
    assert limited.json()["rows"] == [[1, "1250.10"], [2, "0.07"]]
    assert missing.status_code == 404
    assert no_schema.status_code == 400
    assert too_many.status_code == 400


@pytest.mark.req("FR-PREP-007")
async def test_the_use_of_a_connection_is_audited_once_per_user_and_window(site: Site) -> None:
    connection_id = await site.create("bob")
    await site.grant("bob")
    async with await site.api.session("bob") as bob:
        for _ in range(3):
            await bob.get(f"{COLLECTION}/{connection_id}/schemas")
        first = await site.audit("connection.used")
        assert [e.outcome for e in first] == ["success"]
        assert set(first[0].details) <= {"window_start", "query_count", "row_count"}
        site.api.clock.advance(6 * 60)
        await bob.get(f"{COLLECTION}/{connection_id}/schemas")
    assert len(await site.audit("connection.used")) == 2


@pytest.mark.req("FR-PREP-007")
async def test_a_source_that_does_not_answer_in_time_is_reported(
    site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    from datalab_api.prepare import connections

    monkeypatch.setattr(connections, "DEADLINE_SECONDS", 0.2)
    site.fake.delay_seconds = 1.0
    async with await site.api.session("bob") as bob:
        answer = await bob.post(f"{COLLECTION}/test", json=site.unsaved())
    assert answer.status_code == 200
    assert answer.json()["ok"] is False
    assert answer.json()["code"] == "timeout"
    assert await object_count(site) == 0


# --- Criterion 5: the outgoing guard ---------------------------------------------------------


@pytest.mark.req("NFR-SEC-022")
@pytest.mark.req("T-SRC-02")
@pytest.mark.parametrize(
    "host", ["127.0.0.1", "169.254.169.254", "localhost", "10.1.2.3", "unlisted.example.test"]
)
async def test_a_destination_the_guard_forbids_is_refused_and_never_connected_to(
    site: Site, host: str
) -> None:
    settings = {"host": host, "port": 5432, "database": "crm", "tls": {"verify": True}}
    async with await site.api.session("bob") as bob:
        tested = await bob.post(f"{COLLECTION}/test", json=site.unsaved(settings=settings))
        created = await bob.post(COLLECTION, json=site.body(settings=settings))
    assert tested.status_code == 200
    assert tested.json()["ok"] is False
    assert tested.json()["code"] == "destination_refused"
    assert created.status_code == 422
    assert created.json()["errors"][0]["path"] == "/settings/host"
    assert created.json()["errors"][0]["code"] == "destination_refused"
    assert site.fake.calls == []
    assert await object_count(site) == 0


@pytest.mark.req("NFR-SEC-022")
async def test_a_port_that_is_not_allowed_is_refused(site: Site) -> None:
    settings = {"host": HOST, "port": 6543, "database": "crm", "tls": {"verify": True}}
    async with await site.api.session("bob") as bob:
        tested = await bob.post(f"{COLLECTION}/test", json=site.unsaved(settings=settings))
    assert tested.json()["code"] == "destination_refused"
    assert site.fake.calls == []


@pytest.mark.req("NFR-SEC-022")
async def test_an_allowed_name_that_resolves_to_an_internal_address_is_refused(site: Site) -> None:
    async def internal(name: str, port: int) -> list[egress.Address]:
        return [ipaddress.ip_address("127.0.0.1")]

    app: Any = site.api.transport.app
    app.state.egress_guard = lambda allowed: egress.Guard(
        allowed, resolver=internal, container_networks=()
    )
    async with await site.api.session("bob") as bob:
        tested = await bob.post(f"{COLLECTION}/test", json=site.unsaved())
    assert tested.json()["code"] == "destination_refused"
    assert site.fake.calls == []


@pytest.mark.req("NFR-SEC-022")
async def test_the_networks_of_the_platform_are_refused_even_when_listed(site: Site) -> None:
    app: Any = site.api.transport.app

    async def internal(name: str, port: int) -> list[egress.Address]:
        return [ipaddress.ip_address("172.18.0.7")]

    app.state.egress_guard = lambda allowed: egress.Guard(
        allowed,
        resolver=internal,
        container_networks=(ipaddress.ip_network("172.18.0.0/16"),),
    )
    async with await site.api.session("bob") as bob:
        tested = await bob.post(f"{COLLECTION}/test", json=site.unsaved())
    assert tested.json()["code"] == "destination_refused"
    assert site.fake.calls == []


@pytest.mark.req("NFR-SEC-022")
async def test_a_destination_an_administrator_adds_is_then_allowed(site: Site) -> None:
    host = {"host": "newly.example.test", "port": 5432, "database": "crm", "tls": {"verify": True}}
    async with await site.api.session("bob") as bob:
        before = await bob.post(f"{COLLECTION}/test", json=site.unsaved(settings=host))
    assert before.json()["code"] == "destination_refused"
    async with await site.api.session("ada") as ada:
        current = await ada.get("/api/v1/admin/network")
        added = await ada.put(
            "/api/v1/admin/network",
            json={
                "items": [{"purpose": "data_source", "host": "newly.example.test", "ports": [5432]}]
            },
            headers={"If-Match": current.headers["ETag"]},
        )
        assert added.status_code == 200, added.text
    async with await site.api.session("bob") as bob:
        after = await bob.post(f"{COLLECTION}/test", json=site.unsaved(settings=host))
    assert after.json()["ok"] is True


# --- Criterion 6: TLS --------------------------------------------------------------------------


AUTHORITY: Final = (
    "-----BEGIN CERTIFICATE-----\nMIIBhTCCASugAwIBAgIUdGVzdA==\n-----END CERTIFICATE-----\n"
)


@pytest.mark.req("FR-PREP-008")
async def test_a_certificate_that_is_not_one_is_refused(site: Site) -> None:
    settings = {
        "host": HOST,
        "port": 5432,
        "database": "crm",
        "tls": {"verify": True, "ca_certificate": "not a certificate"},
    }
    async with await site.api.session("bob") as bob:
        refused = await bob.post(COLLECTION, json=site.body(settings=settings))
    assert refused.status_code == 422
    assert refused.json()["errors"][0]["path"] == "/settings/tls/ca_certificate"
    assert refused.json()["errors"][0]["code"] == "invalid_certificate"


@pytest.mark.req("FR-PREP-008")
async def test_turning_verification_off_is_audited_once_when_it_changes(site: Site) -> None:
    off = {"host": HOST, "port": 5432, "database": "crm", "tls": {"verify": False}}
    verified = await site.create("bob")
    assert await site.audit("connection.tls_verification_disabled") == []
    unverified = await site.create("bob", settings=off, name="No check")
    [event] = await site.audit("connection.tls_verification_disabled")
    assert event.object_id == uuid.UUID(unverified)
    assert event.details == {"connection_type": "fake"}
    assert event.outcome == "success"
    async with await site.api.session("bob") as bob:
        # Turning it off on a verified connection is a change that is audited...
        again = {"user": USER, "password": PHRASE}
        await bob.patch(f"{COLLECTION}/{verified}", json={"settings": off, "credentials": again})
        # ... and saving the connection that is already unverified again is not a second event.
        await bob.patch(f"{COLLECTION}/{unverified}", json={"name": "Still no check"})
        shown = await bob.get(f"{COLLECTION}/{verified}")
    assert shown.json()["settings"]["tls"]["verify"] is False
    assert len(await site.audit("connection.tls_verification_disabled")) == 2
    # The connector got the choice: it is the one that connects without checking.
    assert any(not target.settings.tls.verify for _, target in site.fake.calls)


@pytest.mark.req("FR-PREP-008")
async def test_verification_is_on_unless_the_connection_says_otherwise(site: Site) -> None:
    async with await site.api.session("bob") as bob:
        made = await bob.post(
            COLLECTION,
            json=site.body(settings={"host": HOST, "port": 5432, "database": "crm"}),
        )
    assert made.status_code == 201
    assert made.json()["settings"]["tls"] == {"verify": True}
    [(_, target)] = site.fake.calls
    assert target.settings.tls.verify is True


@pytest.mark.req("FR-PREP-004")
@pytest.mark.parametrize(
    "bad",
    [
        {"name": ""},
        {"name": "x" * 256},
        {"settings": {"host": "", "port": 5432, "database": "crm"}},
        {"settings": {"host": HOST, "port": 0, "database": "crm"}},
        {"settings": {"host": HOST, "port": 70000, "database": "crm"}},
        {"settings": {"host": "bad host", "port": 5432, "database": "crm"}},
        {"credentials": {"user": "", "password": "x"}},
        {"credentials": {"user": "u" * 300, "password": "x"}},
        {"credentials": {"user": "u", "password": "x" * 5000}},
        {"credentials": {"user": "u", "password": "x", "token": "y"}},
        {"settings": {"host": HOST, "port": 5432, "database": "crm", "dsn": "x"}},
    ],
)
async def test_an_invalid_connection_is_refused(site: Site, bad: dict[str, Any]) -> None:
    async with await site.api.session("bob") as bob:
        refused = await bob.post(COLLECTION, json=site.body(**bad))
    assert refused.status_code == 400
    assert await object_count(site) == 0
    assert site.fake.calls == []


@pytest.mark.req("FR-PREP-004")
async def test_a_viewer_creates_no_connection_and_a_stranger_sees_none(site: Site) -> None:
    async with await site.api.session("dan") as dan:
        assert (await dan.post(COLLECTION, json=site.body())).status_code == 403
        assert (await dan.post(f"{COLLECTION}/test", json=site.unsaved())).status_code == 403
    async with await site.api.session("eve") as eve:
        assert (await eve.post(COLLECTION, json=site.body())).status_code == 404
    assert site.fake.calls == []
    assert await object_count(site) == 0


@pytest.mark.req("FR-PREP-007")
def test_a_cell_of_a_preview_is_its_exact_value() -> None:
    import datetime
    import decimal

    from datalab_api.prepare import connections

    cell = connections.cell
    assert cell(None) is None
    assert cell(True) is True
    assert cell(12) == 12
    assert cell(2**53 - 1) == 2**53 - 1
    # Past what a JSON number carries exactly in a browser: the text.
    assert cell(2**53) == str(2**53)
    assert cell(-(2**60)) == str(-(2**60))
    assert cell(decimal.Decimal("1250.10")) == "1250.10"
    assert cell(decimal.Decimal("0.1") + decimal.Decimal("0.2")) == "0.3"
    assert cell(1.5) == 1.5
    assert cell(float("nan")) == "nan"
    assert cell(float("inf")) == "inf"
    assert cell(datetime.date(2024, 1, 3)) == "2024-01-03"
    assert cell(datetime.datetime(2024, 1, 3, 4, 5, 6, tzinfo=datetime.UTC)) == (
        "2024-01-03T04:05:06+00:00"
    )
    assert cell(b"\x00\xff") == "AP8="
    assert cell(uuid.UUID(int=5)) == str(uuid.UUID(int=5))


@pytest.mark.req("NFR-SEC-022")
async def test_without_a_test_guard_the_application_uses_the_real_one(api_site: ApiSite) -> None:
    """The seam of these tests is absent from a real application: its guard is the plain one, which
    refuses what no one allowed."""
    from datalab_api.prepare import outgoing
    from starlette.requests import Request

    app: Any = api_site.transport.app
    assert getattr(app.state, "egress_guard", None) is None
    request = Request({"type": "http", "app": app, "headers": []})
    guard = outgoing.guard(request, egress.AllowList())
    with pytest.raises(egress.RefusedError):
        await guard.check("data_source", "10.1.2.3", 5432)
