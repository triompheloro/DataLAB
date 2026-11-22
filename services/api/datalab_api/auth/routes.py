# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sign-in, sign-out and the signed-in user of a request (resources.md, "Session and profile";
authentication.md, "Sessions").

- `GET /auth/start` keeps a sign-in request (state, nonce, PKCE verifier, the path to return
  to), puts its state in a cookie of this browser, and sends the browser to the identity server.
- `GET /auth/callback` takes that request once, checks that the state matches the browser's
  cookie, exchanges the code, checks the identity token, provisions the user and opens the
  session. Every refusal opens nothing and is audited (`auth.sign_in_failed`).
- `POST /auth/logout` ends the session and names where the identity server ends its own.
- `signed_in` is the dependency of every endpoint that needs a user with a session. On a
  state-changing request it also checks the request forgery token and the `Origin` header. A
  personal token is refused there (403): tokens and sessions are managed from a session only.
- `caller` is the dependency of endpoints that a personal token may also call (#37): with a
  token, the scope the endpoint needs (`read` for a safe method, `write` otherwise, unless the
  endpoint names another), and no forgery checks.
"""

import base64
import hashlib
import ipaddress
import secrets
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Annotated, Final, Literal
from urllib.parse import urlsplit

from datalab_common import envelope, events
from datalab_common.clock import Clock
from datalab_common.config import SecretValue
from datalab_common.database import Database
from datalab_common.errors import (
    NotAuthenticatedError,
    PermissionDeniedError,
    ReauthenticationRequiredError,
    ServiceUnavailableError,
)
from datalab_common.ratelimit import RateLimiter
from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import delete, insert
from sqlalchemy.ext.asyncio import AsyncConnection

from datalab_api.audit import service as audit
from datalab_api.audit.schemas import Actor, Auth, Entry
from datalab_api.auth import limits, sessions, tokens
from datalab_api.auth.oidc import LEEWAY_SECONDS, Identity, Provider, SignInError
from datalab_api.auth.provisioning import provision
from datalab_api.auth.schemas import Reauthentication, ReauthenticationRequest, SignOut
from datalab_api.authz import service as authz
from datalab_api.db.tables import sign_in_request

SIGN_IN_COOKIE: Final = "__Host-dl_sign_in"
SIGN_IN_MINUTES: Final = 10
# After a sign-out the identity server could not end, the next sign-in asks for a password.
SIGNED_OUT_COOKIE: Final = "__Host-dl_signed_out"
SIGNED_OUT_SECONDS: Final = 24 * 3600
SIGNED_OUT_PATH: Final = "/signed-out"
SAFE_METHODS: Final = frozenset({"GET", "HEAD", "OPTIONS"})
MAX_RETURN: Final = 2000

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


@dataclass(frozen=True)
class Authentication:
    """What the auth module needs, kept in `app.state.authentication`."""

    database: Database
    provider: Provider
    clock: Clock
    lifetimes: sessions.Lifetimes
    origin: str
    method: str  # "local" with the bundled identity server, "federated" with another issuer
    # Counters in Valkey; None counts the sign-in limits in PostgreSQL and relaxes the others.
    limiter: RateLimiter | None = None
    rates: limits.Rates = field(default_factory=limits.Rates)

    def rate_limiter(self) -> RateLimiter:
        return self.limiter or RateLimiter(None, self.clock)

    async def limit_sign_in(self, request: Request) -> None:
        """10 sign-in requests a minute per address, counted in PostgreSQL without Valkey."""
        await limits.enforce(
            self.rate_limiter(),
            request,
            self.rates.sign_in,
            client_address(request) or "unknown",
            fallback=limits.PostgresCounter(self.database, self.clock),
        )


def _authentication(request: Request) -> Authentication:
    found: Authentication | None = getattr(request.app.state, "authentication", None)
    if found is None:  # DL_HOSTNAME is not set: nothing can sign in
        raise ServiceUnavailableError()
    return found


Context = Annotated[Authentication, Depends(_authentication)]


def safe_return(path: str | None) -> str:
    """A path of this site to return to after sign-in; "/" for anything else (an address of
    another origin, a scheme, a protocol-relative or backslashed path, control characters)."""
    if not path or len(path) > MAX_RETURN or not path.startswith("/") or path.startswith("//"):
        return "/"
    if "\\" in path or any(ord(character) < 0x20 or ord(character) == 0x7F for character in path):
        return "/"
    parts = urlsplit(path)
    return path if not parts.scheme and not parts.netloc else "/"


def client_address(request: Request) -> str | None:
    """The browser's address: the gateway, the API's only caller with a browser behind it,
    puts it in `X-Forwarded-For`."""
    forwarded = request.headers.get("x-forwarded-for", "")
    candidate = (
        forwarded.split(",")[-1].strip()
        if forwarded
        else (request.client.host if request.client else "")
    )
    try:
        return str(ipaddress.ip_address(candidate))
    except ValueError:
        return None


def _challenge(verifier: str) -> str:
    return (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    )


async def start_sign_in(
    context: Authentication,
    connection: AsyncConnection,
    *,
    return_to: str,
    session_id: uuid.UUID | None,
    login: bool = False,
) -> tuple[str, str]:
    """Keep a sign-in request; the identity server's address and the state for the cookie."""
    state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
    now = context.clock.now()
    await connection.execute(delete(sign_in_request).where(sign_in_request.c.expires_at <= now))
    await connection.execute(
        insert(sign_in_request).values(
            state_hash=sessions.digest(state),
            nonce=nonce,
            code_verifier=verifier,
            return_to=return_to,
            reauthenticated_session_id=session_id,
            created_at=now,
            expires_at=now + timedelta(minutes=SIGN_IN_MINUTES),
        )
    )
    address = await context.provider.authorization_url(
        state=state,
        nonce=nonce,
        challenge=_challenge(verifier),
        fresh=session_id is not None,
        login=login,
    )
    return address, state


@router.get(
    "/start",
    status_code=302,
    response_class=RedirectResponse,
    openapi_extra=authz.requires("—", scope=None),
)
async def start(
    context: Context,
    request: Request,
    return_to: Annotated[str | None, Query(max_length=MAX_RETURN)] = None,
) -> RedirectResponse:
    """Send the browser to the identity server (FR-WS-001); after a sign-out the issuer could not
    end, ask the person to authenticate again, once ("Sign-out (#89)")."""
    await context.limit_sign_in(request)
    signed_out = SIGNED_OUT_COOKIE in request.cookies
    try:
        async with context.database.transaction() as connection:
            address, state = await start_sign_in(
                context,
                connection,
                return_to=safe_return(return_to),
                session_id=None,
                login=signed_out,
            )
    except SignInError:
        raise ServiceUnavailableError() from None  # the issuer does not answer
    response = RedirectResponse(address, status_code=302)
    response.set_cookie(
        SIGN_IN_COOKIE,
        state,
        max_age=SIGN_IN_MINUTES * 60,
        path="/",
        secure=True,
        httponly=True,
        samesite="lax",
    )
    if signed_out:
        response.delete_cookie(
            SIGNED_OUT_COOKIE, path="/", secure=True, httponly=True, samesite="lax"
        )
    return response


@dataclass(frozen=True)
class Pending:
    nonce: str
    verifier: str
    return_to: str
    reauthenticated: uuid.UUID | None
    created_at: datetime


async def _take(connection: AsyncConnection, state: str, now: datetime) -> Pending | None:
    """The sign-in request of this state, removed: it is used once."""
    found = (
        await connection.execute(
            delete(sign_in_request)
            .where(sign_in_request.c.state_hash == sessions.digest(state))
            .returning(
                sign_in_request.c.nonce,
                sign_in_request.c.code_verifier,
                sign_in_request.c.return_to,
                sign_in_request.c.reauthenticated_session_id,
                sign_in_request.c.expires_at,
                sign_in_request.c.created_at,
            )
        )
    ).first()
    if found is None or found.expires_at <= now:
        return None
    return Pending(
        found.nonce,
        found.code_verifier,
        found.return_to,
        found.reauthenticated_session_id,
        found.created_at,
    )


async def _refuse(context: Authentication, request: Request, reason: str) -> NotAuthenticatedError:
    await audit.record_refused(
        context.database,
        Entry(
            event="auth.sign_in_failed",
            actor=Actor.system(),
            auth=Auth.session(),
            outcome="denied",
            details={"method": context.method, "reason": reason},
            source_addr=client_address(request),
        ),
    )
    return NotAuthenticatedError()


@router.get(
    "/callback",
    status_code=302,
    response_class=RedirectResponse,
    openapi_extra=authz.requires("—", scope=None),
)
async def callback(
    context: Context,
    request: Request,
    code: Annotated[str | None, Query(max_length=4096)] = None,
    state: Annotated[str | None, Query(max_length=512)] = None,
) -> RedirectResponse:
    """Complete the sign-in and open the session (FR-WS-001, FR-WS-006)."""
    await context.limit_sign_in(request)
    cookie = request.cookies.get(SIGN_IN_COOKIE)
    if not state or not cookie or not secrets.compare_digest(state.encode(), cookie.encode()):
        raise await _refuse(context, request, "state")
    now = context.clock.now()
    async with context.database.transaction() as connection:
        pending = await _take(connection, state, now)
    if pending is None:
        raise await _refuse(context, request, "state")
    try:
        if not code:
            raise SignInError("code")
        token = await context.provider.exchange(code, pending.verifier)
        identity = await context.provider.identity(token, pending.nonce)
        opened = await _open(context, request, identity, SecretValue(token), pending, now)
    except SignInError as refused:
        raise await _refuse(context, request, refused.reason) from None
    response = RedirectResponse(pending.return_to, status_code=302)
    set_session_cookies(response, opened.token, context.lifetimes)
    response.delete_cookie(SIGN_IN_COOKIE, path="/", secure=True, httponly=True, samesite="lax")
    return response


async def _open(
    context: Authentication,
    request: Request,
    identity: Identity,
    id_token: SecretValue,
    pending: Pending,
    now: datetime,
) -> sessions.Opened:
    address = client_address(request)
    masters = master_keys(request)
    async with context.database.transaction() as connection:
        provisioned = await provision(
            connection, identity, origin=context.method, now=now, address=address
        )
        if pending.reauthenticated is not None:
            # The issuer must have authenticated the person after the request: one that ignores
            # prompt=login gives back an older `auth_time`, or none (OIDC Core 3.1.2.1).
            asked = pending.created_at.timestamp() - LEEWAY_SECONDS
            if identity.authenticated_at is None or identity.authenticated_at < asked:
                raise SignInError("reauthentication")
            # The same person, on the session that asked: a new identifier (authentication.md,
            # "Renewal"), never a second session.
            renewed = await sessions.renew(
                connection,
                pending.reauthenticated,
                provisioned.user_id,
                two_factor=identity.two_factor,
                now=now,
                id_token=id_token,
                masters=masters,
            )
            if renewed is None:
                raise SignInError("reauthentication")
            opened = renewed
        else:
            opened = await sessions.open_session(
                connection,
                user_id=provisioned.user_id,
                method=context.method,
                two_factor=identity.two_factor,
                idp_session_id=identity.session_id,
                address=address,
                user_agent=request.headers.get("user-agent"),
                now=now,
                lifetimes=context.lifetimes,
                id_token=id_token,
                masters=masters,
            )
        entries = [
            *provisioned.entries,
            Entry(
                event="auth.sign_in",
                actor=Actor.user(provisioned.user_id),
                auth=Auth.session(),
                details={
                    "method": context.method,
                    "two_factor": identity.two_factor,
                    "session_id": opened.session_id,
                },
                source_addr=address,
            ),
        ]
        # Last before the commit: the audit chain's lock is held from here (audit.md).
        for entry in entries:
            await audit.record(connection, entry, clock=context.clock)
    return opened


def set_session_cookies(response: Response, token: str, lifetimes: sessions.Lifetimes) -> None:
    seconds = int(lifetimes.maximum.total_seconds())
    response.set_cookie(
        sessions.COOKIE,
        token,
        max_age=seconds,
        path="/",
        secure=True,
        httponly=True,
        samesite="lax",
    )
    # Readable by the page, which sends it back in X-DL-CSRF; it reveals nothing of the session.
    response.set_cookie(
        sessions.CSRF_COOKIE,
        sessions.csrf_token(token),
        max_age=seconds,
        path="/",
        secure=True,
        httponly=False,
        samesite="lax",
    )


def clear_session_cookies(response: Response) -> None:
    response.delete_cookie(sessions.COOKIE, path="/", secure=True, httponly=True, samesite="lax")
    response.delete_cookie(
        sessions.CSRF_COOKIE, path="/", secure=True, httponly=False, samesite="lax"
    )


@dataclass(frozen=True)
class SignedIn:
    """The user of a request, with its session."""

    session: sessions.Current
    token: str
    address: str | None


BEARER: Final = "bearer "


async def signed_in(context: Context, request: Request) -> SignedIn:
    """The signed-in user, or 401. A state-changing request is also refused, with 403, without
    the session's request forgery token or from another origin (T-NET-03); so is any request
    carrying a personal token."""
    if "authorization" in request.headers:
        raise PermissionDeniedError()
    token = request.cookies.get(sessions.COOKIE)
    if not token or len(token) > 128:
        raise NotAuthenticatedError()
    async with context.database.transaction() as connection:
        found = await sessions.current(
            connection, token, now=context.clock.now(), lifetimes=context.lifetimes
        )
    if found is None:
        raise NotAuthenticatedError()
    await limits.enforce(context.rate_limiter(), request, context.rates.session, str(found.user_id))
    if request.method not in SAFE_METHODS:
        same_origin = request.headers.get("origin") == context.origin
        if not same_origin or not sessions.csrf_matches(
            token, request.headers.get(sessions.CSRF_HEADER)
        ):
            raise PermissionDeniedError()
    return SignedIn(found, token, client_address(request))


User = Annotated[SignedIn, Depends(signed_in)]


@dataclass(frozen=True)
class Caller:
    """The user of a request made with a session or with a personal token."""

    user_id: uuid.UUID
    is_platform_admin: bool
    address: str | None
    session: sessions.Current | None = None
    api_token: tokens.Use | None = None

    @property
    def auth(self) -> Auth:
        """How the request authenticated, for its audit events."""
        if self.api_token is not None:
            return Auth.api_token(self.api_token.token_id)
        return Auth.session()


async def _token_caller(
    context: Authentication, request: Request, scope: tokens.Scope | None
) -> Caller:
    header = request.headers["authorization"]
    # A token request never carries the session (application-security.md, "CSRF and origin").
    if sessions.COOKIE in request.cookies or not header[: len(BEARER)].lower() == BEARER:
        raise NotAuthenticatedError()
    address = client_address(request)
    async with context.database.transaction() as connection:
        found = await tokens.authenticate(
            connection, header[len(BEARER) :], now=context.clock.now(), address=address
        )
    if isinstance(found, tokens.Rejected):
        await audit.record_refused(
            context.database,
            Entry(
                event="auth.token_rejected",
                actor=Actor.system(),
                auth=Auth.api_token(found.token_id),
                outcome="denied",
                details={"token_id": found.token_id, "reason": found.reason},
                source_addr=address,
            ),
        )
    if not isinstance(found, tokens.Use):
        raise NotAuthenticatedError()
    await limits.enforce(
        context.rate_limiter(), request, context.rates.api_token, str(found.token_id)
    )
    needed = scope or ("read" if request.method in SAFE_METHODS else "write")
    if needed not in found.scopes:
        raise PermissionDeniedError()
    return Caller(found.user_id, found.is_platform_admin, address, api_token=found)


def caller(scope: tokens.Scope | None = None) -> Callable[..., Awaitable[Caller]]:
    """The dependency of an endpoint a personal token may call with `scope`; by default `read`
    for a safe method and `write` for any other."""

    async def dependency(context: Context, request: Request) -> Caller:
        if "authorization" in request.headers:
            return await _token_caller(context, request, scope)
        user = await signed_in(context, request)
        return Caller(
            user.session.user_id,
            user.session.is_platform_admin,
            user.address,
            session=user.session,
        )

    return dependency


AnyCaller = Annotated[Caller, Depends(caller())]


@router.post("/logout", openapi_extra=authz.requires("signed in", scope=None))
async def logout(context: Context, user: User, request: Request, response: Response) -> SignOut:
    """End the session (FR-WS-005); its open tabs hear it at once (realtime.md, "Session"). The
    answer names where the browser ends the identity server's session ("Sign-out (#89)")."""
    async with context.database.transaction() as connection:
        id_token = await sessions.identity_token(
            connection, master_keys(request), user.session.session_id
        )
        await sessions.revoke(connection, user.session.session_id, now=context.clock.now())
        await audit.record(
            connection,
            Entry(
                event="auth.sign_out",
                actor=Actor.user(user.session.user_id),
                auth=Auth.session(),
                details={"session_id": user.session.session_id},
                source_addr=user.address,
            ),
            clock=context.clock,
        )
    await session_ended_event(request, user.session.session_id, "signed_out")
    clear_session_cookies(response)
    ending = await context.provider.end_session_url(id_token, context.origin + SIGNED_OUT_PATH)
    if ending is not None:
        return SignOut(location=ending)
    # The identity server's session stays: the next sign-in from this browser asks again.
    response.set_cookie(
        SIGNED_OUT_COOKIE,
        "1",
        max_age=SIGNED_OUT_SECONDS,
        path="/",
        secure=True,
        httponly=True,
        samesite="lax",
    )
    return SignOut(location=SIGNED_OUT_PATH)


def master_keys(request: Request) -> envelope.MasterKeys | None:
    """The master keys of the secrets envelope; None when the service has none (some tests),
    and then no identity token is kept."""
    found: envelope.MasterKeys | None = getattr(request.app.state, "masters", None)
    return found


@router.post("/reauthenticate", openapi_extra=authz.requires("signed in", scope=None))
async def reauthenticate(
    context: Context, user: User, wanted: ReauthenticationRequest
) -> Reauthentication:
    """Start a fresh authentication of the signed-in user, for a sensitive action
    (authentication.md, "Re-authentication"); the callback renews this session instead of
    opening another."""
    try:
        async with context.database.transaction() as connection:
            address, state = await start_sign_in(
                context,
                connection,
                return_to=safe_return(wanted.return_to),
                session_id=user.session.session_id,
            )
    except SignInError:
        raise ServiceUnavailableError() from None  # the issuer does not answer
    response = JSONResponse(Reauthentication(location=address).model_dump())
    response.set_cookie(
        SIGN_IN_COOKIE,
        state,
        max_age=SIGN_IN_MINUTES * 60,
        path="/",
        secure=True,
        httponly=True,
        samesite="lax",
    )
    return response  # type: ignore[return-value]  # the model's JSON with the sign-in cookie


async def session_ended(
    context: Authentication, session_id: uuid.UUID
) -> Literal["revoked", "deactivated", "expired"] | None:
    """Why a session has ended, or None while it is live: the check of an open event stream."""
    async with context.database.transaction() as connection:
        return await sessions.ended(
            connection, session_id, now=context.clock.now(), lifetimes=context.lifetimes
        )


async def session_ended_event(
    request: Request,
    session_id: uuid.UUID,
    reason: Literal["signed_out", "revoked"],
) -> None:
    """Tell the open tabs of a session that ended, after its transaction (#86)."""
    await events.channel(request.app).publish(
        events.Event(
            "session.ended", {"reason": reason}, (events.Audience.of_sessions(session_id),)
        )
    )


RECENT: Final = timedelta(minutes=10)


async def recently_authenticated(context: Context, user: User) -> SignedIn:
    """The signed-in user, authenticated within the last 10 minutes; otherwise 403
    `reauthentication_required`, and the client starts POST /auth/reauthenticate."""
    if context.clock.now() - user.session.authenticated_at > RECENT:
        raise ReauthenticationRequiredError()
    return user


RecentUser = Annotated[SignedIn, Depends(recently_authenticated)]
