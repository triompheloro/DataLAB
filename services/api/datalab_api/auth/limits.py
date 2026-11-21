# SPDX-License-Identifier: AGPL-3.0-or-later
"""The API's rate limits (authentication.md, "Rate limits"; #43).

- Sign-in (`/auth/start`, `/auth/callback`): 10 a minute per client address
  (`DL_RATE_LIMIT_SIGN_IN`); counted in PostgreSQL when Valkey does not answer.
- A request with a personal token: 600 a minute per token (`DL_RATE_LIMIT_TOKEN`); relaxed
  without Valkey.
- A request with a session: 1,200 a minute per user (`DL_RATE_LIMIT_SESSION`); relaxed without
  Valkey.

A request over its limit is refused with 429 `rate_limited`, `Retry-After` and the `RateLimit-*`
headers; a request within it carries the `RateLimit-*` headers of its count.
"""

from dataclasses import dataclass, field
from datetime import timedelta
from typing import Final

from datalab_common.clock import Clock
from datalab_common.database import Database
from datalab_common.ratelimit import Decision, Limit, RateLimiter
from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert
from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from datalab_api.db.tables import rate_limit_counter

STATE_KEY: Final = "rate_limit"


@dataclass(frozen=True)
class Rates:
    """The limits in force; the defaults of authentication.md unless the settings change them."""

    sign_in: Limit = field(default=Limit("sign_in", 10))
    api_token: Limit = field(default=Limit("api_token", 600))
    session: Limit = field(default=Limit("session", 1200))

    @classmethod
    def per_minute(cls, *, sign_in: int, api_token: int, session: int) -> Rates:
        return cls(
            Limit("sign_in", sign_in), Limit("api_token", api_token), Limit("session", session)
        )


class PostgresCounter:
    """The sign-in limits' counters while Valkey does not answer."""

    def __init__(self, database: Database, clock: Clock) -> None:
        self._database = database
        self._clock = clock

    async def increment(self, name: str, *, ttl_seconds: int) -> int:
        now = self._clock.now()
        async with self._database.transaction() as connection:
            await connection.execute(
                delete(rate_limit_counter).where(rate_limit_counter.c.expires_at <= now)
            )
            added = insert(rate_limit_counter).values(
                name=name, count=1, expires_at=now + timedelta(seconds=ttl_seconds)
            )
            count = (
                await connection.execute(
                    added.on_conflict_do_update(
                        index_elements=[rate_limit_counter.c.name],
                        set_={"count": rate_limit_counter.c.count + 1},
                    ).returning(rate_limit_counter.c.count)
                )
            ).scalar_one()
        return int(count)


async def enforce(
    limiter: RateLimiter,
    request: Request,
    limit: Limit,
    key: str,
    *,
    fallback: PostgresCounter | None = None,
) -> None:
    """Count this request against `limit` for `key`; 429 when it is over."""
    decision: Decision | None = await limiter.count(limit, key, fallback=fallback)
    if decision is None:
        return
    if not decision.allowed:
        raise decision.refusal()
    request.state.rate_limit = decision.headers()


class RateLimitHeaders:
    """Adds the `RateLimit-*` headers of a counted request to its response."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                found: dict[str, str] = scope.get("state", {}).get(STATE_KEY, {})
                message["headers"] = [
                    *message.get("headers", []),
                    *[(name.lower().encode(), value.encode()) for name, value in found.items()],
                ]
            await send(message)

        await self.app(scope, receive, with_headers)
