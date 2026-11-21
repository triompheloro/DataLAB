# SPDX-License-Identifier: AGPL-3.0-or-later
"""Accounts at the bundled identity server, through the administration interface of the
`datalab` realm (#57, decision 15; authentication.md, "Administration console").

DataLab signs in as the confidential client `datalab-admin` (client credentials); its service
account holds `manage-users` and `view-users` of that realm only. A temporary password is passed
through and never kept, logged or returned in an error.
"""

import secrets
from dataclasses import dataclass, field
from typing import Final, Protocol

# datalab: internal-network — the bundled identity server, inside the deployment
import httpx
from datalab_common.config import SecretValue

ADMIN_CLIENT_ID: Final = "datalab-admin"
ADMIN_CREDENTIAL_FILE: Final = "admin_client_secret"
BUNDLED_BASE: Final = "https://keycloak:8443/auth"
REALM: Final = "datalab"


class AccountExistsError(Exception):
    """The identity server already holds an account with this email."""


class AccountsUnavailableError(Exception):
    """The identity server could not be reached or refused DataLab's client."""


def temporary_password() -> str:
    """24 random characters: within the realm's policy (length 12 to 128, not a known one)."""
    return secrets.token_urlsafe(18)


class Accounts(Protocol):
    async def create(self, email: str, display_name: str, password: str) -> str:
        """The new account's subject; the password must be replaced at first sign-in."""
        ...

    async def remove(self, subject: str) -> None: ...


@dataclass
class BundledAccounts:
    """The `Accounts` of the bundled Keycloak."""

    http: httpx.AsyncClient
    client_secret: SecretValue = field(repr=False)
    base: str = BUNDLED_BASE

    async def _headers(self) -> dict[str, str]:
        answer = await self._send(
            "POST",
            f"{self.base}/realms/{REALM}/protocol/openid-connect/token",
            data={
                "grant_type": "client_credentials",
                "client_id": ADMIN_CLIENT_ID,
                "client_secret": self.client_secret.reveal(),
            },
        )
        if answer.status_code != 200:
            raise AccountsUnavailableError(f"token: {answer.status_code}")
        token = answer.json().get("access_token")
        if not isinstance(token, str):
            raise AccountsUnavailableError("token: no access token")
        return {"Authorization": f"Bearer {token}"}

    async def _send(self, method: str, url: str, **options: object) -> httpx.Response:
        try:
            return await self.http.request(method, url, **options)  # type: ignore[arg-type]
        except httpx.HTTPError as error:
            # The error's text may hold the request; only its kind is kept.
            raise AccountsUnavailableError(type(error).__name__) from None

    def _admin(self, path: str) -> str:
        return f"{self.base}/admin/realms/{REALM}{path}"

    async def create(self, email: str, display_name: str, password: str) -> str:
        body = {
            "username": email,
            "email": email,
            "emailVerified": True,
            "enabled": True,
            "firstName": display_name,
            "credentials": [{"type": "password", "value": password, "temporary": True}],
        }
        answer = await self._send(
            "POST", self._admin("/users"), headers=await self._headers(), json=body
        )
        if answer.status_code == 409:
            raise AccountExistsError()
        location = str(answer.headers.get("location", ""))
        if answer.status_code != 201 or "/users/" not in location:
            raise AccountsUnavailableError(f"create: {answer.status_code}")
        subject: str = location.rsplit("/", 1)[-1]
        return subject

    async def remove(self, subject: str) -> None:
        answer = await self._send(
            "DELETE", self._admin(f"/users/{subject}"), headers=await self._headers()
        )
        if answer.status_code not in (204, 404):
            raise AccountsUnavailableError(f"remove: {answer.status_code}")
