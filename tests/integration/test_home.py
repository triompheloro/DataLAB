# SPDX-License-Identifier: AGPL-3.0-or-later
"""Recent objects and favourites (WP-M1-13 part e; FR-NAV-001; #63, decision 12)."""

import pytest

from .conftest import ApiSite, assert_conforms
from .test_catalogue_objects import an_object, team

pytestmark = pytest.mark.anyio


@pytest.mark.req("FR-NAV-001")
async def test_recent_lists_the_last_opened_first_and_drops_what_is_gone(
    api_site: ApiSite,
) -> None:
    workspace_id, people = await team(api_site)
    first = await an_object(api_site, workspace_id, people["ada"])
    second = await an_object(api_site, workspace_id, people["ada"])
    gone = await an_object(api_site, workspace_id, people["ada"])
    async with await api_site.session("carol") as carol:
        for object_id in (first, gone, second):
            await carol.get(f"/api/v1/objects/{object_id}")
            api_site.clock.advance(60)
        await carol.get(f"/api/v1/objects/{first}")
        answer = await carol.get("/api/v1/me/recent")
        assert_conforms(answer, "GET", "/api/v1/me/recent")
        assert [item["id"] for item in answer.json()["items"]] == [
            str(first),
            str(second),
            str(gone),
        ]
    async with await api_site.session("ada") as ada:
        await ada.delete(f"/api/v1/objects/{gone}")
    async with await api_site.session("carol") as carol:
        listed = (await carol.get("/api/v1/me/recent")).json()["items"]
        assert [item["id"] for item in listed] == [str(first), str(second)]
    async with await api_site.session("bob") as bob:
        # Each person's own visits only.
        assert (await bob.get("/api/v1/me/recent")).json()["items"] == []


@pytest.mark.req("FR-NAV-001")
async def test_recent_gives_at_most_fifty(api_site: ApiSite) -> None:
    workspace_id, people = await team(api_site)
    async with await api_site.session("carol") as carol:
        for _ in range(52):
            object_id = await an_object(api_site, workspace_id, people["ada"])
            await carol.get(f"/api/v1/objects/{object_id}")
            api_site.clock.advance(1)
        assert len((await carol.get("/api/v1/me/recent")).json()["items"]) == 50


@pytest.mark.req("FR-NAV-001")
async def test_favourites_are_added_once_removed_and_limited_to_what_is_visible(
    api_site: ApiSite,
) -> None:
    workspace_id, people = await team(api_site)
    report = await an_object(api_site, workspace_id, people["ada"])
    async with await api_site.session("carol") as carol:
        for _ in range(2):
            assert (await carol.put(f"/api/v1/me/favourites/{report}")).status_code == 204
        answer = await carol.get("/api/v1/me/favourites")
        assert_conforms(answer, "GET", "/api/v1/me/favourites")
        [item] = answer.json()["items"]
        assert (item["id"], item["my_permission"]) == (str(report), "view")
    async with await api_site.session("dan") as dan:
        # Someone who cannot see it can neither mark it nor learn it exists.
        assert (await dan.put(f"/api/v1/me/favourites/{report}")).status_code == 404
        assert (await dan.get("/api/v1/me/favourites")).json()["items"] == []
    async with await api_site.session("ada") as ada:
        await ada.delete(f"/api/v1/objects/{report}")
    async with await api_site.session("carol") as carol:
        assert (await carol.get("/api/v1/me/favourites")).json()["items"] == []
    async with await api_site.session("ada") as ada:
        await ada.post(f"/api/v1/objects/{report}/restore")
    async with await api_site.session("carol") as carol:
        assert len((await carol.get("/api/v1/me/favourites")).json()["items"]) == 1
        for _ in range(2):
            assert (await carol.delete(f"/api/v1/me/favourites/{report}")).status_code == 204
        assert (await carol.get("/api/v1/me/favourites")).json()["items"] == []


@pytest.mark.req("FR-NAV-001")
async def test_favourites_go_page_by_page(api_site: ApiSite) -> None:
    workspace_id, people = await team(api_site)
    async with await api_site.session("carol") as carol:
        for _ in range(3):
            object_id = await an_object(api_site, workspace_id, people["ada"])
            await carol.put(f"/api/v1/me/favourites/{object_id}")
        first = (await carol.get("/api/v1/me/favourites", params={"limit": "2"})).json()
        rest = (
            await carol.get(
                "/api/v1/me/favourites", params={"limit": "2", "cursor": first["next_cursor"]}
            )
        ).json()
    assert len(first["items"]) == 2
    assert len(rest["items"]) == 1
    assert "next_cursor" not in rest
