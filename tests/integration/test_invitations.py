# SPDX-License-Identifier: AGPL-3.0-or-later
"""Invitations to the bundled identity server (WP-M1-12 part 5; FR-WS-020; #57, decision 15)."""

import uuid
from typing import Any

import pytest
from datalab_api.db import tables
from sqlalchemy import Select, func, select

from .conftest import ApiSite, assert_conforms

pytestmark = pytest.mark.anyio
PATH = "/api/v1/users/invitations"
ANN = {"email": "ann@example.org", "display_name": "Ann"}


async def rows(site: ApiSite, query: Select[Any]) -> list[Any]:
    async with site.database.transaction() as connection:
        return list((await connection.execute(query)).all())


@pytest.mark.req("FR-WS-020")
async def test_an_invited_person_has_an_account_and_a_personal_workspace(
    api_site: ApiSite,
) -> None:
    await api_site.person("ada", platform_admin=True)
    async with await api_site.session("ada") as ada:
        answer = await ada.post(PATH, json=ANN)
    assert answer.status_code == 201
    assert_conforms(answer, "POST", PATH)
    invited = answer.json()
    password = invited["temporary_password"]
    assert len(password) == 24
    assert answer.headers["Location"] == f"/api/v1/users/{invited['user']['id']}"
    [created] = await rows(api_site, select(tables.user).where(tables.user.c.email == ANN["email"]))
    assert (created.origin, created.status) == ("local", "active")
    assert api_site.accounts.held == {created.subject: ANN["email"]}
    personal = await rows(
        api_site,
        select(tables.workspace_member.c.workspace_id).where(
            tables.workspace_member.c.principal_id == created.id
        ),
    )
    assert len(personal) == 1
    events = await rows(api_site, select(tables.audit_event).order_by(tables.audit_event.c.seq))
    [event] = [item for item in events if item.event == "user.invited"]
    assert event.details == {"user_id": str(created.id), "origin": "local"}
    # The temporary password is shown once: neither kept nor audited.
    assert all(password not in repr(item) for item in events)


@pytest.mark.req("FR-WS-020")
async def test_a_known_email_is_refused_on_either_side(api_site: ApiSite) -> None:
    await api_site.person("ada", platform_admin=True)
    api_site.accounts.held["kc-1"] = "zoe@example.org"
    async with await api_site.session("ada") as ada:
        known_here = await ada.post(PATH, json={"email": "ADA@example.org", "display_name": "A"})
        known_there = await ada.post(PATH, json={"email": "zoe@example.org", "display_name": "Z"})
    assert (known_here.status_code, known_there.status_code) == (409, 409)
    count = await rows(api_site, select(func.count()).select_from(tables.user))
    assert count == [(1,)]


@pytest.mark.req("FR-WS-020")
async def test_without_the_identity_server_nothing_is_created(api_site: ApiSite) -> None:
    await api_site.person("ada", platform_admin=True)
    api_site.accounts.down = True
    async with await api_site.session("ada") as ada:
        assert (await ada.post(PATH, json=ANN)).status_code == 503
        api_site.accounts.down = False
        app: Any = api_site.transport.app
        app.state.accounts = None
        assert (await ada.post(PATH, json=ANN)).status_code == 503
        # With another issuer, accounts come from it at first sign-in.
        app.state.bundled_identity = False
        assert (await ada.post(PATH, json=ANN)).status_code == 409
    assert (
        await rows(api_site, select(tables.user.c.id).where(tables.user.c.email == ANN["email"]))
        == []
    )


@pytest.mark.req("FR-WS-020")
async def test_an_account_datalab_cannot_record_is_removed_again(api_site: ApiSite) -> None:
    await api_site.person("ada", platform_admin=True)
    async with api_site.database.transaction() as connection:
        # A user without that email but with the subject the identity server will give.
        await connection.execute(
            tables.user.insert().values(
                id=uuid.uuid7(),
                email="other@example.org",
                display_name="o",
                subject="fixed-subject",
                origin="local",
            )
        )

    async def fixed(email: str, display_name: str, password: str) -> str:
        api_site.accounts.held["fixed-subject"] = email
        return "fixed-subject"

    api_site.accounts.create = fixed  # type: ignore[method-assign]
    async with await api_site.session("ada") as ada:
        # The unique subject breaks the insert.
        assert (await ada.post(PATH, json=ANN)).status_code == 500
    assert api_site.accounts.removed == ["fixed-subject"]
    assert "fixed-subject" not in api_site.accounts.held


@pytest.mark.req("FR-WS-020")
async def test_only_a_platform_administrator_invites(api_site: ApiSite) -> None:
    await api_site.person("bob")
    async with await api_site.session("bob") as bob:
        assert (await bob.post(PATH, json=ANN)).status_code == 403
    assert api_site.accounts.held == {}
    denied = await rows(
        api_site,
        select(tables.audit_event.c.outcome).where(tables.audit_event.c.event == "user.invited"),
    )
    assert denied == [("denied",)]
