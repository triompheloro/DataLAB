# SPDX-License-Identifier: AGPL-3.0-or-later
"""Allowed outgoing destinations (WP-M1-14 part d; NFR-SEC-022; #70, decision 11)."""

from typing import Any

import pytest
from datalab_api.admin import service as admin
from datalab_api.db import tables
from datalab_common import egress
from sqlalchemy import select
from starlette.requests import Request

from .conftest import ApiSite, assert_conforms

pytestmark = pytest.mark.anyio
PATH = "/api/v1/admin/network"
HOOKS = {"purpose": "webhook", "host": "Hooks.Example.org", "ports": [443]}
DB = {"purpose": "data_source", "host": "10.20.0.0/16", "ports": [5432, 5433]}


async def events(site: ApiSite) -> list[Any]:
    async with site.database.transaction() as connection:
        query = select(tables.audit_event).where(
            tables.audit_event.c.event == "egress.allow_list_changed"
        )
        return list((await connection.execute(query.order_by(tables.audit_event.c.seq))).all())


@pytest.mark.req("NFR-SEC-022")
@pytest.mark.req("T-SRC-02")
async def test_a_platform_administrator_replaces_the_list_beside_the_operators(
    api_site: ApiSite,
) -> None:
    await api_site.person("root", platform_admin=True)
    app: Any = api_site.transport.app
    app.state.egress_operator = egress.parse_operator_list("mail=smtp.example.org:587")
    async with await api_site.session("root") as root:
        first = await root.get(PATH)
        assert_conforms(first, "GET", PATH)
        assert first.json()["items"] == [
            {"purpose": "mail", "host": "smtp.example.org", "ports": [587], "source": "operator"}
        ]
        changed = await root.put(
            PATH, json={"items": [HOOKS, DB]}, headers={"If-Match": first.headers["ETag"]}
        )
        assert_conforms(changed, "PUT", PATH)
        assert [item["host"] for item in changed.json()["items"]] == [
            "smtp.example.org",
            "hooks.example.org",
            "10.20.0.0/16",
        ]
        stale = await root.put(
            PATH, json={"items": []}, headers={"If-Match": first.headers["ETag"]}
        )
        assert stale.status_code == 412
        assert stale.headers["ETag"] == changed.headers["ETag"]
    [event] = await events(api_site)
    assert (event.outcome, event.details) == (
        "success",
        {
            "entry_count": 2,
            "added": ["data_source:10.20.0.0_16", "webhook:hooks.example.org"],
            "removed": [],
            "omitted_count": 0,
        },
    )
    # The guard's list holds both sources.
    async with api_site.database.transaction() as connection:
        found = await admin.allow_list(connection, Request({"type": "http", "app": app}))
    guard = egress.Guard(found, container_networks=())
    assert (await guard.check("data_source", "10.20.9.9", 5433)).port == 5433
    with pytest.raises(egress.RefusedError):
        await guard.check("data_source", "10.21.0.1", 5432)


@pytest.mark.req("NFR-SEC-022")
async def test_a_long_or_hexadecimal_host_is_counted_not_named_in_the_audit(
    api_site: ApiSite,
) -> None:
    long = "internal-my-load-balancer-1234567890.us-west-2.elb.amazonaws.com"
    hexadecimal = "deadbeefdeadbeefdeadbeefdeadbeef.example.org"
    await api_site.person("root", platform_admin=True)
    async with await api_site.session("root") as root:
        added = {"items": [HOOKS, {**HOOKS, "host": long}, {**HOOKS, "host": hexadecimal}]}
        assert (await root.put(PATH, json=added)).status_code == 200
        assert (await root.put(PATH, json={"items": []})).status_code == 200
    first, second = await events(api_site)
    assert first.details == {
        "entry_count": 3,
        "added": ["webhook:hooks.example.org"],
        "removed": [],
        "omitted_count": 2,
    }
    assert second.details == {
        "entry_count": 0,
        "added": [],
        "removed": ["webhook:hooks.example.org"],
        "omitted_count": 2,
    }


@pytest.mark.req("NFR-SEC-022")
@pytest.mark.parametrize(
    "items",
    [
        [{**HOOKS, "host": "bad host"}],
        [{**HOOKS, "purpose": "printer"}],
        [{**HOOKS, "ports": []}],
        [{**HOOKS, "ports": [0]}],
        [{**HOOKS, "ports": list(range(1, 22))}],
        [HOOKS, {**HOOKS, "host": "hooks.example.org"}],
        [{**HOOKS, "owner": "me"}],
    ],
)
async def test_an_invalid_list_is_refused_and_nothing_changes(
    api_site: ApiSite, items: list[dict[str, Any]]
) -> None:
    await api_site.person("root", platform_admin=True)
    async with await api_site.session("root") as root:
        answer = await root.put(PATH, json={"items": items})
        assert answer.status_code == 400
        assert (await root.get(PATH)).json()["items"] == []
    assert await events(api_site) == []


@pytest.mark.req("NFR-SEC-022")
async def test_only_a_platform_administrator_changes_the_list_and_a_refusal_is_audited(
    api_site: ApiSite,
) -> None:
    await api_site.person("ada")
    async with await api_site.session("ada") as ada:
        assert (await ada.get(PATH)).status_code == 403
        assert (await ada.put(PATH, json={"items": [HOOKS]})).status_code == 403
    [event] = await events(api_site)
    assert event.outcome == "denied"
