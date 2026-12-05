# SPDX-License-Identifier: AGPL-3.0-or-later
"""The API service's client of the launcher (sandbox.md, "Launcher"), over mutual TLS with the
`launcher-client` certificate. Nothing of the engine's or the launcher's own messages is passed
on: a failure is "the launcher is unavailable"."""

# datalab: internal-network — the launcher, one of DataLab's own services, at DL_LAUNCHER_URL
import ssl
from pathlib import Path
from typing import Final

import httpx
from datalab_common import tls
from pydantic import BaseModel, ValidationError

CLIENT: Final = "launcher-client"
TIMEOUT_SECONDS: Final = 30.0


class UnavailableError(Exception):
    """The launcher did not do what was asked."""


class LauncherStatus(BaseModel):
    """The launcher's answer about one sandbox (its `SandboxStatus`)."""

    sandbox_id: str
    kind: str
    state: str
    workspace_id: str
    user_id: str
    object_id: str
    reason: str | None = None
    exit_code: int | None = None
    oom_killed: bool = False
    address: str | None = None
    output: str | None = None


def context(secrets_path: Path) -> ssl.SSLContext:
    """TLS 1.3 to the launcher, presenting the certificate of the launcher's callers."""
    return tls.client_context(secrets_path, CLIENT)


class LauncherClient:
    def __init__(self, client: httpx.AsyncClient) -> None:
        self.client = client

    @classmethod
    def connect(cls, address: str, secrets_path: Path) -> LauncherClient:
        return cls(
            httpx.AsyncClient(
                base_url=address, verify=context(secrets_path), timeout=TIMEOUT_SECONDS
            )
        )

    async def _call(
        self, method: str, path: str, *, body: object = None, missing: bool = False
    ) -> LauncherStatus | None:
        try:
            answer = await self.client.request(method, path, json=body)
        except httpx.HTTPError:
            raise UnavailableError("the launcher cannot be reached") from None
        if answer.status_code == 404 and missing:
            return None
        if answer.status_code >= 300:
            raise UnavailableError(f"the launcher answered {answer.status_code}")
        try:
            return LauncherStatus.model_validate(answer.json())
        except ValueError, ValidationError:
            raise UnavailableError("the launcher answered with something unexpected") from None

    async def create(
        self,
        *,
        sandbox_id: str,
        workspace_id: str,
        user_id: str,
        object_id: str,
        image: str,
        token: str | None,
        seconds: int,
        kind: str = "task",
        job: str | None = None,
    ) -> LauncherStatus:
        body: dict[str, object] = {
            "kind": kind,
            "image": image,
            "workspace_id": workspace_id,
            "user_id": user_id,
            "object_id": object_id,
            "sandbox_id": sandbox_id,
            "token": token,
            "resources": {"seconds": seconds},
        }
        if job is not None:
            body["job"] = job
        created = await self._call("POST", "/v1/sandboxes", body=body)
        assert created is not None  # noqa: S101 - a 404 is only allowed for `missing`
        return created

    async def status(self, sandbox_id: str) -> LauncherStatus | None:
        return await self._call("GET", f"/v1/sandboxes/{sandbox_id}", missing=True)

    async def stop(self, sandbox_id: str) -> LauncherStatus | None:
        return await self._call("DELETE", f"/v1/sandboxes/{sandbox_id}", missing=True)

    async def close(self) -> None:
        await self.client.aclose()
