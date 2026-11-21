# SPDX-License-Identifier: AGPL-3.0-or-later
"""Request limits of every service (WP-M1-14 part b, acceptance criterion 2; NFR-SEC-008;
application-security.md, "API"; #70, decision 7).

A body over 1 MB, nested deeper than 32 levels, of another type than JSON, or with a field the
schema does not know is refused with a problem response naming the fault, before the handler.
"""

import json
from collections.abc import Iterator
from typing import Annotated, Any

import httpx
import pytest
from datalab_common import schemas, web
from fastapi.testclient import TestClient
from pydantic import Field, StringConstraints

ONE_MEGABYTE = 1024 * 1024
reached: list[str] = []


class Thing(schemas.Request):
    name: Annotated[str, StringConstraints(max_length=100)]
    parts: list[Annotated[str, StringConstraints(max_length=10)]] = Field(
        default_factory=list, max_length=5
    )


def client() -> TestClient:
    app = web.create_app("test")

    @app.post("/things")
    async def create(thing: Thing) -> dict[str, str]:
        reached.append(thing.name)
        return {"name": thing.name}

    @app.post("/things/{name}/touch", status_code=204)
    async def touch(name: str) -> None:
        reached.append(name)

    return TestClient(app)


@pytest.fixture(autouse=True)
def nothing_reached() -> None:
    reached.clear()


def problem(answer: httpx.Response) -> dict[str, Any]:
    assert answer.headers["content-type"] == "application/problem+json"
    body: dict[str, Any] = answer.json()
    return body


@pytest.mark.req("NFR-SEC-008")
def test_a_valid_request_reaches_the_handler() -> None:
    answer = client().post("/things", json={"name": "a", "parts": ["b"]})
    assert answer.status_code == 200
    assert reached == ["a"]


@pytest.mark.req("NFR-SEC-008")
@pytest.mark.req("T-NET-06")
def test_a_body_over_one_megabyte_is_refused() -> None:
    padded = json.dumps({"name": "a" + " " * ONE_MEGABYTE})
    answer = client().post("/things", content=padded, headers={"content-type": "application/json"})
    assert answer.status_code == 413
    assert problem(answer)["code"] == "payload_too_large"
    assert reached == []


@pytest.mark.req("NFR-SEC-008")
@pytest.mark.req("T-NET-06")
def test_a_streamed_body_over_one_megabyte_is_refused() -> None:
    def chunks() -> Iterator[bytes]:
        yield b'{"name": "'
        for _ in range(17):
            yield b"a" * 65536
        yield b'"}'

    answer = client().post(
        "/things", content=chunks(), headers={"content-type": "application/json"}
    )
    assert answer.status_code == 413
    assert reached == []


@pytest.mark.req("NFR-SEC-008")
@pytest.mark.req("T-NET-06")
def test_nesting_deeper_than_32_levels_is_refused_naming_the_fault() -> None:
    deep = '{"name": "a", "x": ' + "[" * 33 + "]" * 33 + "}"
    answer = client().post("/things", content=deep, headers={"content-type": "application/json"})
    assert answer.status_code == 400
    body = problem(answer)
    assert body["code"] == "malformed_request"
    [entry] = body["errors"]
    assert (entry["path"], entry["code"]) == ("/body", "too_deep")
    # Brackets inside a string are text, not nesting.
    text = json.dumps({"name": "[" * 50})
    fine = client().post("/things", content=text, headers={"content-type": "application/json"})
    assert fine.status_code == 200


@pytest.mark.req("NFR-SEC-008")
@pytest.mark.parametrize(
    "kind", ["text/plain", "application/x-www-form-urlencoded", "multipart/form-data; boundary=x"]
)
def test_a_body_of_another_type_than_json_is_refused(kind: str) -> None:
    answer = client().post("/things", content=b'{"name": "a"}', headers={"content-type": kind})
    assert answer.status_code == 415
    assert problem(answer)["code"] == "unsupported_media_type"
    assert reached == []


@pytest.mark.req("NFR-SEC-008")
def test_a_body_without_a_type_is_refused_and_no_body_needs_none() -> None:
    answer = client().post("/things", content=b'{"name": "a"}', headers={"content-type": ""})
    assert answer.status_code == 415
    assert client().post("/things/a/touch").status_code == 204
    charset = client().post(
        "/things",
        content=b'{"name": "a"}',
        headers={"content-type": "application/json; charset=utf-8"},
    )
    assert charset.status_code == 200


@pytest.mark.req("NFR-SEC-008")
@pytest.mark.req("T-API-01")
def test_an_unknown_field_is_refused_naming_it() -> None:
    answer = client().post("/things", json={"name": "a", "owner_id": "me"})
    assert answer.status_code == 400
    [entry] = problem(answer)["errors"]
    assert (entry["path"], entry["code"]) == ("/body/owner_id", "unknown_field")
    assert reached == []


@pytest.mark.req("NFR-SEC-008")
def test_bounds_are_enforced() -> None:
    too_long = client().post("/things", json={"name": "a" * 101})
    too_many = client().post("/things", json={"name": "a", "parts": ["b"] * 6})
    assert (too_long.status_code, too_many.status_code) == (400, 400)
    assert reached == []
