# SPDX-License-Identifier: AGPL-3.0-or-later
from collections.abc import AsyncIterator

import pytest
from datalab_common import correlation, errors
from datalab_common.clock import ManualClock
from datalab_common.testing import CapturedLogs
from datalab_common.web import create_app, metrics_app
from fastapi import FastAPI
from fastapi.testclient import TestClient
from prometheus_client import generate_latest
from pydantic import BaseModel, ConfigDict

GATEWAY = "4bf92f3577b34da6a3ce929d0e0e4736"
PLANTED = "Planted-Secret-9912"


class Item(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    size: int


def build(clock: ManualClock, ready: bool = True) -> FastAPI:
    async def check() -> bool:
        return ready

    app = create_app("test", clock=clock, readiness={"storage": check})

    @app.get("/items/{item_id}")
    async def read_item(item_id: int) -> dict[str, int]:
        clock.advance(0.25)
        if item_id == 0:
            raise errors.NotFoundError
        if item_id == 1:
            raise RuntimeError(PLANTED)
        if item_id == 2:
            raise errors.ServiceUnavailableError(retry_after=5)
        return {"id": item_id}

    @app.post("/items")
    async def create_item(item: Item) -> dict[str, str]:
        return {"name": item.name}

    return app


def error_lines(captured: CapturedLogs, reference: str) -> list[dict[str, object]]:
    return [
        line for line in captured.lines() if line["level"] == "error" and reference in str(line)
    ]


@pytest.mark.req("NFR-OPS-004")
def test_health_and_readiness_answer(clock: ManualClock) -> None:
    client = TestClient(build(clock))
    assert client.get("/healthz").json() == {"status": "ok"}
    ready = client.get("/readyz")
    assert (ready.status_code, ready.json()) == (
        200,
        {"status": "ready", "checks": {"storage": "ok"}},
    )


@pytest.mark.req("NFR-OPS-004")
def test_readiness_fails_when_a_check_fails_or_raises(clock: ManualClock) -> None:
    client = TestClient(build(clock, ready=False))
    response = client.get("/readyz")
    assert (response.status_code, response.json()["status"]) == (503, "not_ready")

    async def broken() -> bool:
        raise OSError(PLANTED)

    app = create_app("test", clock=clock, readiness={"database": broken})
    response = TestClient(app).get("/readyz")
    assert response.json() == {"status": "not_ready", "checks": {"database": "failed"}}
    assert PLANTED not in response.text


@pytest.mark.req("NFR-REL-007")
def test_an_unhandled_exception_returns_problem_json_logged_once(
    clock: ManualClock, captured: CapturedLogs
) -> None:
    response = TestClient(build(clock)).get("/items/1", headers={"X-DL-Request-Id": GATEWAY})
    body = response.json()
    assert response.status_code == 500
    assert response.headers["content-type"] == "application/problem+json"
    assert body["code"] == "internal_error"
    assert body["reference"] == GATEWAY == response.headers["X-DL-Request-Id"]
    assert PLANTED not in response.text
    assert "Traceback" not in response.text
    assert "test_web.py" not in response.text
    (logged,) = error_lines(captured, GATEWAY)
    assert logged["event"] == "http.unhandled_exception"
    assert logged["exception_type"] == "builtins.RuntimeError"
    assert PLANTED not in "\n".join(captured.raw())


@pytest.mark.req("NFR-REL-007")
def test_a_server_side_datalab_error_is_logged_once_with_its_reference(
    clock: ManualClock, captured: CapturedLogs
) -> None:
    response = TestClient(build(clock)).get("/items/2", headers={"X-DL-Request-Id": GATEWAY})
    assert (response.status_code, response.headers["Retry-After"]) == (503, "5")
    assert len(error_lines(captured, GATEWAY)) == 1


@pytest.mark.req("NFR-REL-007")
def test_a_client_error_is_problem_json_and_not_an_error_line(
    clock: ManualClock, captured: CapturedLogs
) -> None:
    response = TestClient(build(clock)).get("/items/0", headers={"Accept-Language": "fr"})
    assert response.status_code == 404
    assert response.json()["title"] == "Introuvable"
    assert response.json()["reference"] == response.headers["X-DL-Request-Id"]
    assert not [line for line in captured.lines() if line["level"] == "error"]


@pytest.mark.req("NFR-REL-007")
@pytest.mark.parametrize(
    ("path", "method", "status", "code"),
    [("/nowhere", "GET", 404, "not_found"), ("/items/3", "DELETE", 405, "method_not_allowed")],
)
def test_framework_errors_are_problem_json(
    clock: ManualClock, path: str, method: str, status: int, code: str
) -> None:
    response = TestClient(build(clock)).request(method, path)
    assert (response.status_code, response.json()["code"]) == (status, code)
    assert response.headers["content-type"] == "application/problem+json"


@pytest.mark.req("NFR-REL-007")
def test_an_invalid_body_is_a_400_with_pointers_and_no_echoed_value(clock: ManualClock) -> None:
    client = TestClient(build(clock))
    response = client.post("/items", json={"size": PLANTED, "extra": 1})
    body = response.json()
    assert (response.status_code, body["code"]) == (400, "malformed_request")
    assert sorted((item["path"], item["code"]) for item in body["errors"]) == [
        ("/body/extra", "unknown_field"),
        ("/body/name", "missing"),
        ("/body/size", "invalid_value"),
    ]
    assert PLANTED not in response.text
    broken = client.post(
        "/items", content=b"{not json", headers={"content-type": "application/json"}
    )
    assert [item["code"] for item in broken.json()["errors"]] == ["invalid_json"]


@pytest.mark.req("NFR-OPS-005")
def test_every_response_carries_the_correlation_identifier(clock: ManualClock) -> None:
    client = TestClient(build(clock))
    assert (
        client.get("/items/5", headers={"X-DL-Request-Id": GATEWAY}).headers["X-DL-Request-Id"]
        == GATEWAY
    )
    created = client.get("/items/5").headers["X-DL-Request-Id"]
    assert correlation.valid(created)
    assert created != GATEWAY


@pytest.mark.req("NFR-OPS-004")
@pytest.mark.req("NFR-OPS-005")
def test_each_request_writes_one_info_line_with_its_identifier(
    clock: ManualClock, captured: CapturedLogs
) -> None:
    TestClient(build(clock)).get("/items/5?filter=" + PLANTED, headers={"X-DL-Request-Id": GATEWAY})
    lines = [line for line in captured.lines() if line["event"] == "http.request"]
    assert lines == [
        {
            "time": "2026-11-17T09:30:00.250Z",
            "level": "info",
            "service": "test",
            "event": "http.request",
            "correlation_id": GATEWAY,
            "user_id": None,
            "message": "Request answered",
            "method": "GET",
            "route": "/items/{item_id}",
            "status": 200,
            "duration_ms": 250.0,
        }
    ]
    assert PLANTED not in "\n".join(captured.raw())


def test_health_checks_are_logged_at_debug_level(
    clock: ManualClock, captured: CapturedLogs
) -> None:
    TestClient(build(clock)).get("/healthz")
    (line,) = [line for line in captured.lines() if line["event"] == "http.request"]
    assert line["level"] == "debug"


@pytest.mark.req("NFR-OPS-004")
def test_request_metrics_use_route_templates(clock: ManualClock) -> None:
    app = build(clock)
    client = TestClient(app)
    client.get("/items/5")
    client.get("/items/6")
    client.get("/nowhere/7")
    text = generate_latest(app.state.datalab.registry).decode()
    assert (
        'datalab_test_http_requests_total{method="GET",route="/items/{item_id}",status="200"} 2.0'
        in text
    )
    assert 'route="unmatched",status="404"' in text
    assert "datalab_test_http_request_duration_seconds_bucket" in text


@pytest.mark.req("NFR-OPS-004")
def test_the_metrics_endpoint_serves_the_prometheus_format(clock: ManualClock) -> None:
    app = build(clock)
    TestClient(app).get("/items/5")
    response = TestClient(metrics_app(app)).get("/")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    assert "datalab_test_http_requests_total" in response.text


def test_no_documentation_page_is_served(clock: ManualClock) -> None:
    client = TestClient(build(clock))
    assert {client.get(path).status_code for path in ("/docs", "/redoc", "/openapi.json")} == {404}


def test_a_failure_after_the_response_started_is_logged_without_a_second_response(
    clock: ManualClock, captured: CapturedLogs
) -> None:
    from starlette.responses import StreamingResponse

    app = build(clock)

    async def chunks() -> AsyncIterator[bytes]:
        yield b"first"
        raise RuntimeError(PLANTED)

    @app.get("/stream")
    async def stream() -> StreamingResponse:
        return StreamingResponse(chunks())

    response = TestClient(app).get("/stream", headers={"X-DL-Request-Id": GATEWAY})
    assert response.content == b"first"
    assert len(error_lines(captured, GATEWAY)) == 1


def test_lifespan_events_pass_through_the_middleware(clock: ManualClock) -> None:
    started: list[bool] = []
    app = build(clock)
    app.router.on_startup.append(lambda: started.append(True))
    with TestClient(app) as client:
        assert client.get("/healthz").status_code == 200
    assert started == [True]


@pytest.mark.req("NFR-OPS-004")
def test_an_unknown_method_is_counted_under_a_bounded_label(clock: ManualClock) -> None:
    app = build(clock)
    client = TestClient(app)
    for method in ("FOO1", "FOO2", "XYZZY"):
        client.request(method, "/healthz")
    text = generate_latest(app.state.datalab.registry).decode()
    assert "FOO1" not in text
    assert 'method="other",route="/healthz",status="405"} 3.0' in text


@pytest.mark.req("NFR-REL-007")
def test_a_405_keeps_its_allow_header(clock: ManualClock) -> None:
    response = TestClient(build(clock)).delete("/items/3")
    assert response.headers["Allow"] == "GET"


@pytest.mark.req("NFR-REL-007")
@pytest.mark.parametrize(
    ("status", "code"),
    [
        (406, "not_acceptable"),
        (415, "unsupported_media_type"),
        (418, "malformed_request"),
        (501, "internal_error"),
    ],
)
def test_framework_statuses_map_to_codes(clock: ManualClock, status: int, code: str) -> None:
    from starlette.exceptions import HTTPException

    app = build(clock)

    @app.get("/teapot")
    async def teapot() -> None:
        raise HTTPException(status)

    response = TestClient(app).get("/teapot")
    assert response.json()["code"] == code
