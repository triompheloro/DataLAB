# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pages, unknown resources and failing dependencies of WP-M1-12's operations (FR-WS-020, -023,
FR-NB-046)."""

import uuid
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from datalab_api.auth import service as auth
from datalab_api.catalogue import service as catalogue
from datalab_api.db import tables
from datalab_common.errors import NotAuthenticatedError
from sqlalchemy import insert

from .conftest import ApiSite

pytestmark = pytest.mark.anyio


async def pages(client: httpx.AsyncClient, path: str) -> list[list[Any]]:
    """Every page of a listing, one item at a time."""
    found: list[list[Any]] = []
    cursor: str | None = None
    while True:
        params = {"limit": "1", **({"cursor": cursor} if cursor else {})}
        answer = (await client.get(path, params=params)).json()
        found.append(answer["items"])
        cursor = answer.get("next_cursor")
        if cursor is None:
            return found


@pytest.mark.req("FR-WS-020")
async def test_the_listings_go_page_by_page(api_site: ApiSite) -> None:
    await api_site.person("ada", platform_admin=True)
    bob_id = await api_site.person("bob")
    async with await api_site.session("ada") as ada:
        for name in ("one", "two"):
            await ada.post("/api/v1/groups", json={"name": name})
        workspace_id = (await ada.post("/api/v1/workspaces", json={"name": "W"})).json()["id"]
        await ada.put(
            f"/api/v1/workspaces/{workspace_id}/members/{bob_id}",
            json={"principal_type": "user", "role": "viewer"},
        )
        for name in ("A_KEY", "B_KEY"):
            await ada.put(f"/api/v1/workspaces/{workspace_id}/secrets/{name}", json={"value": "v"})
        assert [len(page) for page in await pages(ada, "/api/v1/users")] == [1, 1]
        assert [len(page) for page in await pages(ada, "/api/v1/groups")] == [1, 1]
        members = await pages(ada, f"/api/v1/workspaces/{workspace_id}/members")
        secrets = await pages(ada, f"/api/v1/workspaces/{workspace_id}/secrets")
    assert [len(page) for page in members] == [1, 1]
    assert [page[0]["name"] for page in secrets] == ["A_KEY", "B_KEY"]


@pytest.mark.req("FR-WS-020")
async def test_unknown_groups_users_and_members_are_not_found(api_site: ApiSite) -> None:
    await api_site.person("ada", platform_admin=True)
    bob_id = await api_site.person("bob")
    unknown = uuid.uuid7()
    async with await api_site.session("ada") as ada:
        group_id = (await ada.post("/api/v1/groups", json={"name": "g"})).json()["id"]
        await ada.post("/api/v1/groups", json={"name": "taken"})
        assert (await ada.patch(f"/api/v1/groups/{unknown}", json={"name": "x"})).status_code == 404
        same = await ada.patch(f"/api/v1/groups/{group_id}", json={"name": "g"})
        assert same.json()["name"] == "g"
        taken = await ada.patch(f"/api/v1/groups/{group_id}", json={"name": "taken"})
        assert taken.status_code == 409
        assert (await ada.put(f"/api/v1/groups/{group_id}/members/{unknown}")).status_code == 404
        not_in = await ada.delete(f"/api/v1/groups/{group_id}/members/{bob_id}")
        assert not_in.status_code == 404
        assert (await ada.put(f"/api/v1/groups/{group_id}/members/{bob_id}")).status_code == 204
        assert (await ada.delete(f"/api/v1/groups/{group_id}/members/{bob_id}")).status_code == 204
        absent = await ada.patch(f"/api/v1/users/{unknown}", json={"attributes": {"a": "b"}})
        assert absent.status_code == 404
        # Removing an attribute that is not set changes nothing.
        unset = await ada.patch(f"/api/v1/users/{bob_id}", json={"attributes": {"a": None}})
        assert unset.status_code == 200


@pytest.mark.req("FR-NB-046")
async def test_without_master_keys_secrets_answer_unavailable(api_site: ApiSite) -> None:
    await api_site.person("ada", platform_admin=True)
    async with await api_site.session("ada") as ada:
        workspace_id = (await ada.post("/api/v1/workspaces", json={"name": "W"})).json()["id"]
        app: Any = api_site.transport.app
        app.state.masters = None
        put = await ada.put(f"/api/v1/workspaces/{workspace_id}/secrets/KEY", json={"value": "v"})
    assert put.status_code == 503


@pytest.mark.req("FR-WS-020")
async def test_an_account_that_cannot_be_removed_again_is_logged(
    api_site: ApiSite, caplog: pytest.LogCaptureFixture
) -> None:
    await api_site.person("ada", platform_admin=True)
    async with api_site.database.transaction() as connection:
        await connection.execute(
            insert(tables.user).values(
                id=uuid.uuid7(),
                email="other@example.org",
                display_name="o",
                subject="fixed-subject",
                origin="local",
            )
        )

    async def fixed(email: str, display_name: str, password: str) -> str:
        return "fixed-subject"

    async def unreachable(subject: str) -> None:
        raise auth.AccountsUnavailableError("down")

    api_site.accounts.create = fixed  # type: ignore[method-assign]
    api_site.accounts.remove = unreachable  # type: ignore[method-assign]
    invitation = {"email": "ann@example.org", "display_name": "Ann"}
    async with await api_site.session("ada") as ada:
        assert (await ada.post("/api/v1/users/invitations", json=invitation)).status_code == 500
    assert "could not be removed from the identity server" in caplog.text


@pytest.mark.req("FR-WS-023")
async def test_a_user_gone_since_authentication_is_not_authenticated(api_site: ApiSite) -> None:
    context: Any = SimpleNamespace(database=api_site.database)
    with pytest.raises(NotAuthenticatedError):
        await catalogue.security(context, auth.Caller(uuid.uuid7(), False, None))
