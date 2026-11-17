# SPDX-License-Identifier: AGPL-3.0-or-later
"""The API service with its database (WP-M1-03 criterion 1, WP-M1-04 criterion 5)."""

import json
import os
import secrets
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest
from datalab_api.app import build
from datalab_api.db import migrate
from datalab_api.settings import ApiSettings
from datalab_common import config
from datalab_common.database import Database
from datalab_common.sql import quote_identifier
from datalab_common.testing_postgres import PostgresServer

pytestmark = pytest.mark.anyio
REQUEST_ID = "4bf92f3577b34da6a3ce929d0e0e4736"


def settings(storage: Path) -> ApiSettings:
    return config.load(ApiSettings, {"DL_STORAGE_PATH": str(storage)})


@pytest.mark.req("NFR-OPS-004")
async def test_the_api_is_ready_once_migrations_are_applied(
    database: Database, tmp_path: Path
) -> None:
    app = build(settings(tmp_path / "storage"), database)
    # In the test's event loop, where the database's connections live.
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://api") as client:
        pending = await client.get("/readyz")
        assert (pending.status_code, pending.json()["checks"]["database"]) == (503, "failed")
        await migrate.upgrade(database.engine)
        ready = await client.get("/readyz")
    assert (ready.status_code, ready.json()) == (
        200,
        {"status": "ready", "checks": {"storage": "ok", "database": "ok"}},
    )


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
        return port


def wait_for(url: str, process: subprocess.Popen[str]) -> httpx.Response:
    deadline = time.monotonic() + 30
    while True:
        try:
            return httpx.get(url, timeout=1, headers={"X-DL-Request-Id": REQUEST_ID})
        except httpx.TransportError:
            if time.monotonic() > deadline or process.poll() is not None:
                raise
            time.sleep(0.1)


@pytest.mark.req("NFR-OPS-004")
@pytest.mark.req("NFR-OPS-005")
async def test_the_api_process_migrates_starts_and_serves_health_metrics_and_logs(
    postgres: PostgresServer, tmp_path: Path
) -> None:
    name = f"api_{secrets.token_hex(6)}"
    await postgres.execute(f"CREATE DATABASE {quote_identifier(name)}")
    secrets_folder = tmp_path / "secrets"
    secrets_folder.mkdir()
    (secrets_folder / "database_password").write_text("unused-with-trust", encoding="utf-8")
    http_port, metrics_port = free_port(), free_port()
    environment = {
        "PATH": os.environ.get("PATH", ""),
        "DL_HTTP_PORT": str(http_port),
        "DL_METRICS_PORT": str(metrics_port),
        "DL_STORAGE_PATH": str(tmp_path / "storage"),
        "DL_SECRETS_PATH": str(secrets_folder),
        "DL_DATABASE_HOST": postgres.host,
        "DL_DATABASE_PORT": str(postgres.port),
        "DL_DATABASE_NAME": name,
        "DL_DATABASE_USER": "postgres",
    }
    process = subprocess.Popen(
        [sys.executable, "-m", "datalab_api"],
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        health = wait_for(f"http://127.0.0.1:{http_port}/healthz", process)
        assert health.json() == {"status": "ok"}
        assert "server" not in health.headers
        ready = httpx.get(f"http://127.0.0.1:{http_port}/readyz", timeout=5)
        assert ready.json() == {"status": "ready", "checks": {"storage": "ok", "database": "ok"}}
        missing = httpx.get(
            f"http://127.0.0.1:{http_port}/no-such-page",
            timeout=1,
            headers={"X-DL-Request-Id": REQUEST_ID},
        )
        assert missing.json()["reference"] == REQUEST_ID
        metrics = httpx.get(f"http://127.0.0.1:{metrics_port}/", timeout=1)
        assert "datalab_api_http_requests_total" in metrics.text
    finally:
        process.terminate()
        out, err = process.communicate(timeout=30)
    lines = [json.loads(line) for line in out.splitlines()]
    assert err == ""
    assert {line["service"] for line in lines} == {"api"}
    assert any(line["event"] == "database.migrated" for line in lines)
    assert any(line["correlation_id"] == REQUEST_ID for line in lines)
    assert "unused-with-trust" not in out
