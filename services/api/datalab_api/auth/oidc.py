# SPDX-License-Identifier: AGPL-3.0-or-later
"""The API service as an OpenID Connect client of one issuer (ADR-0013; runtime-flows.md,
"Sign-in"): authorisation code flow with PKCE, the code exchanged on the back channel, the
identity token checked before anything is trusted.

- **Discovery:** the issuer's document is read once an hour. With the bundled identity server it
  is read from inside the internal network (`https://keycloak:8443/auth/...`), which answers with
  the browser's addresses for the pages and its own for the back channel. The document must name
  the configured issuer.
- **Identity token:** signed with a key of the issuer's key set, by the algorithm that key names
  (one of `ALGORITHMS`, never `none` or a shared-secret one); its issuer, audience, authorised
  party, expiry, issue time and nonce are checked.
"""

import hmac
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Final
from urllib.parse import urlencode

# datalab: internal-network — the OpenID Connect issuer the operator sets in DL_OIDC_ISSUER
import httpx
import jwt
from datalab_common.config import SecretValue

DISCOVERY_PATH: Final = "/.well-known/openid-configuration"
ALGORITHMS: Final = frozenset(
    {"RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384"}
)
DISCOVERY_SECONDS: Final = 3600
KEY_REFRESH_SECONDS: Final = 60
LEEWAY_SECONDS: Final = 60
MAX_GROUPS: Final = 500
MAX_DOCUMENT: Final = 1_000_000
# Methods of the token's `amr` claim that are a second factor (RFC 8176).
SECOND_FACTORS: Final = frozenset({"otp", "mfa", "hwk", "swk", "sms", "totp"})
PLATFORM_ADMIN_ROLE: Final = "platform-admin"
ROLES_CLAIM: Final = "datalab_roles"


class SignInError(Exception):
    """The sign-in cannot complete; `reason` names why, for the audit log, never the detail."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class Endpoints:
    authorization: str
    token: str
    keys: str
    # Where the browser ends the identity server's session, if the issuer publishes one.
    end_session: str | None = None


@dataclass(frozen=True)
class Identity:
    """What DataLab takes from a checked identity token."""

    subject: str
    email: str
    name: str
    groups: tuple[str, ...]
    session_id: str | None
    two_factor: bool
    platform_admin: bool
    # When the person last authenticated at the issuer (`auth_time`), if the token says.
    authenticated_at: float | None = None


class Provider:
    def __init__(
        self,
        *,
        issuer: str,
        discovery: str,
        client_id: str,
        client_secret: SecretValue,
        redirect_uri: str,
        groups_claim: str,
        http: httpx.AsyncClient,
        now: Callable[[], float] = time.time,
    ) -> None:
        self.issuer = issuer
        self.discovery = discovery
        self.client_id = client_id
        self._secret = client_secret
        self.redirect_uri = redirect_uri
        self.groups_claim = groups_claim
        self._http = http
        self._now = now
        self._endpoints: Endpoints | None = None
        self._endpoints_read = 0.0
        self._keys: dict[str, jwt.PyJWK] = {}
        self._keys_read = float("-inf")

    async def _json(self, address: str) -> dict[str, Any]:
        try:
            answer = await self._http.get(address)
            answer.raise_for_status()
            if len(answer.content) > MAX_DOCUMENT:
                raise SignInError("provider")
            document = answer.json()
        except httpx.HTTPError, ValueError:
            raise SignInError("provider") from None
        if not isinstance(document, dict):
            raise SignInError("provider")
        return document

    async def endpoints(self) -> Endpoints:
        if self._endpoints is not None and self._now() - self._endpoints_read < DISCOVERY_SECONDS:
            return self._endpoints
        document = await self._json(self.discovery)
        names = ("authorization_endpoint", "token_endpoint", "jwks_uri")
        if document.get("issuer") != self.issuer or not all(
            isinstance(document.get(name), str) and document[name].startswith("https://")
            for name in names
        ):
            raise SignInError("provider")
        ending = document.get("end_session_endpoint")
        self._endpoints = Endpoints(
            authorization=document["authorization_endpoint"],
            token=document["token_endpoint"],
            keys=document["jwks_uri"],
            end_session=ending
            if isinstance(ending, str) and ending.startswith("https://")
            else None,
        )
        self._endpoints_read = self._now()
        return self._endpoints

    async def authorization_url(
        self, *, state: str, nonce: str, challenge: str, fresh: bool = False, login: bool = False
    ) -> str:
        """Where the browser goes to sign in; `fresh` asks for a new authentication even when
        the identity server still has a session (re-authentication); `login` asks the person to
        authenticate again (after a sign-out the issuer could not end, "Sign-out (#89)")."""
        query = {
            "response_type": "code",
            "client_id": self.client_id,
            "redirect_uri": self.redirect_uri,
            "scope": "openid profile email",
            "state": state,
            "nonce": nonce,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
        if fresh:
            query |= {"prompt": "login", "max_age": "0"}
        elif login:
            query |= {"prompt": "login"}
        return f"{(await self.endpoints()).authorization}?{urlencode(query)}"

    async def end_session_url(self, id_token: SecretValue | None, return_to: str) -> str | None:
        """Where the browser ends the identity server's session and comes back to `return_to`;
        None when the issuer publishes no end-session endpoint or does not answer."""
        try:
            ending = (await self.endpoints()).end_session
        except SignInError:
            return None
        if ending is None:
            return None
        query = {"client_id": self.client_id, "post_logout_redirect_uri": return_to}
        if id_token is not None:
            query = {"id_token_hint": id_token.reveal(), **query}
        return f"{ending}?{urlencode(query)}"

    async def exchange(self, code: str, verifier: str) -> str:
        """The identity token for an authorisation code, from the back channel."""
        endpoints = await self.endpoints()
        try:
            answer = await self._http.post(
                endpoints.token,
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": self.redirect_uri,
                    "code_verifier": verifier,
                },
                auth=(self.client_id, self._secret.reveal()),
            )
        except httpx.HTTPError:
            raise SignInError("provider") from None
        if answer.status_code != 200:
            raise SignInError("code")
        try:
            token = answer.json().get("id_token")
        except ValueError, AttributeError:
            raise SignInError("code") from None
        if not isinstance(token, str):
            raise SignInError("code")
        return token

    async def _key(self, key_id: str) -> jwt.PyJWK:
        if key_id not in self._keys and self._now() - self._keys_read >= KEY_REFRESH_SECONDS:
            document = await self._json((await self.endpoints()).keys)
            try:
                found = jwt.PyJWKSet.from_dict(document)
            except jwt.PyJWTError:
                raise SignInError("provider") from None
            self._keys = {key.key_id: key for key in found.keys if key.key_id}
            self._keys_read = self._now()
        if key_id not in self._keys:
            raise SignInError("token")
        return self._keys[key_id]

    async def identity(self, token: str, nonce: str) -> Identity:
        """The identity in a token from the back channel, once every check passes."""
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError:
            raise SignInError("token") from None
        key = await self._key(str(header.get("kid", "")))
        algorithm = key.algorithm_name
        if algorithm not in ALGORITHMS or header.get("alg") != algorithm:
            raise SignInError("token")
        try:
            # The times are checked below, against the service's clock.
            claims = jwt.decode(
                token,
                key.key,
                algorithms=[algorithm],
                audience=self.client_id,
                issuer=self.issuer,
                options={
                    "require": ["exp", "iat", "iss", "aud", "sub", "nonce"],
                    "verify_exp": False,
                    "verify_iat": False,
                    "verify_nbf": False,
                },
            )
        except jwt.PyJWTError:
            raise SignInError("token") from None
        self._check_times(claims)
        self._check_party(claims)
        if not isinstance(claims["nonce"], str) or not hmac.compare_digest(
            claims["nonce"].encode(), nonce.encode()
        ):
            raise SignInError("token")
        return self._identity(claims)

    def _check_times(self, claims: dict[str, Any]) -> None:
        now = self._now()
        times = [claims.get(name) for name in ("exp", "iat", "nbf")]
        if not all(isinstance(value, int | float) for value in times[:2]):
            raise SignInError("token")
        expires, issued, not_before = times
        if expires <= now - LEEWAY_SECONDS or issued > now + LEEWAY_SECONDS:  # type: ignore[operator]
            raise SignInError("token")
        if not_before is not None and (
            not isinstance(not_before, int | float) or not_before > now + LEEWAY_SECONDS
        ):
            raise SignInError("token")

    def _check_party(self, claims: dict[str, Any]) -> None:
        audience = claims["aud"]
        several = isinstance(audience, list) and len(audience) > 1
        party = claims.get("azp")
        if (several or party is not None) and party != self.client_id:
            raise SignInError("token")

    def _identity(self, claims: dict[str, Any]) -> Identity:
        subject, email = claims.get("sub"), claims.get("email")
        if (
            not isinstance(subject, str)
            or not subject
            or not isinstance(email, str)
            or "@" not in email
        ):
            raise SignInError("token")
        return Identity(
            subject=subject,
            email=email,
            name=display_name(claims, email),
            groups=groups(claims.get(self.groups_claim)),
            session_id=claims["sid"] if isinstance(claims.get("sid"), str) else None,
            two_factor=bool(SECOND_FACTORS & set(strings(claims.get("amr")))),
            platform_admin=PLATFORM_ADMIN_ROLE in strings(claims.get(ROLES_CLAIM)),
            authenticated_at=_time(claims.get("auth_time")),
        )


def _time(value: object) -> float | None:
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else None


def strings(value: object) -> list[str]:
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


def groups(value: object) -> tuple[str, ...]:
    """Group names from the groups claim: strings, without the path's leading slash."""
    names = {item.strip().lstrip("/") for item in strings(value)}
    return tuple(sorted(name for name in names if 0 < len(name) <= 255))[:MAX_GROUPS]


def display_name(claims: dict[str, Any], email: str) -> str:
    name = claims.get("name")
    if isinstance(name, str) and name.strip():
        return name.strip()[:200]
    parts = [claims.get(part) for part in ("given_name", "family_name")]
    joined = " ".join(part.strip() for part in parts if isinstance(part, str) and part.strip())
    return joined[:200] or email
