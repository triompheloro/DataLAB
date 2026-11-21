# SPDX-License-Identifier: AGPL-3.0-or-later
"""The API's rate limits (authentication.md, "Rate limits"; #43).

| Limit | Per minute | Key | When Valkey does not answer |
|---|---|---|---|
| Sign-in (`/auth/start`, `/auth/callback`) | 10 | the client's address | counted in PostgreSQL |
| A request with a personal token | 600 | the token | relaxed |
| A request with a session | 1,200 | the user | relaxed |

A request over its limit is refused with 429 `rate_limited`, `Retry-After` and the `RateLimit-*`
headers; a request within it carries the `RateLimit-*` headers of its count.
"""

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

SIGN_IN: Final = Limit("sign_in", 10)
API_TOKEN: Final = Limit("api_token", 600)
SESSION: Final = Limit("session", 1200)
STATE_KEY: Final = "rate_limit"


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
