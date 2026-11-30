# SPDX-License-Identifier: AGPL-3.0-or-later
"""The launcher's four operations over HTTP, and what they refuse (NFR-SEC-020, T-LCH-01)."""

from typing import Any

import pytest
from datalab_common.clock import ManualClock
from datalab_launcher.app import build
from datalab_launcher.service import Launcher
from datalab_launcher.settings import LauncherSettings
from datalab_launcher.testing import FakeRuntime, request_body
from fastapi.testclient import TestClient


@pytest.fixture
def client(runtime: FakeRuntime, settings: LauncherSettings, clock: ManualClock) -> TestClient:
    return TestClient(build(Launcher(runtime, settings, clock), settings))


@pytest.mark.req("NFR-SEC-020")
def test_create_status_list_and_stop(client: TestClient) -> None:
    created = client.post("/v1/sandboxes", json=request_body())
    assert created.status_code == 201
    sandbox = created.json()["sandbox_id"]
    assert created.json()["isolation"] == "development"
    assert client.get(f"/v1/sandboxes/{sandbox}").json()["state"] == "running"
    assert [s["sandbox_id"] for s in client.get("/v1/sandboxes?workspace_id=ws-1").json()] == [
        sandbox
    ]
    stopped = client.delete(f"/v1/sandboxes/{sandbox}")
    assert stopped.status_code == 200
    assert stopped.json()["reason"] == "requested"


@pytest.mark.req("T-LCH-01")
@pytest.mark.parametrize(
    "changes",
    [{"image": "sha256:" + "9" * 64}, {"privileged": True}, {"resources": {"memory_mb": 10**6}}],
)
def test_a_request_outside_the_template_is_refused_and_starts_nothing(
    client: TestClient, runtime: FakeRuntime, changes: dict[str, Any]
) -> None:
    refused = client.post("/v1/sandboxes", json=request_body(**changes))
    # An image that is not registered is a refused value (422); a malformed request, 400.
    assert refused.status_code == (422 if "image" in changes else 400)
    assert runtime.specs == {}


@pytest.mark.req("NFR-SEC-021")
def test_a_refusal_never_echoes_the_token(client: TestClient) -> None:
    wrong = {"token": "secret value!", "kind": "nope"}
    refused = client.post("/v1/sandboxes", json=request_body(**wrong))
    assert refused.status_code == 400
    assert "secret value" not in refused.text


@pytest.mark.req("T-LCH-01")
def test_an_identifier_that_is_not_a_sandbox_id_is_refused(client: TestClient) -> None:
    assert client.get("/v1/sandboxes/..%2F..%2Fetc").status_code in {400, 404}
    assert client.delete("/v1/sandboxes/not-an-id").status_code == 400
    assert client.get("/v1/sandboxes/" + "f" * 32).status_code == 404
    assert client.get("/v1/sandboxes").status_code == 400  # a workspace is required
