# SPDX-License-Identifier: AGPL-3.0-or-later
"""Rate limits (authentication.md, "Rate limits"; API conventions, "Errors").

A limit is a number of requests per minute for one key: an address, a user, a token. Requests are
counted in fixed windows of one minute, read from the service's clock, so that a test controls
them: the counter of a key in a window is `<limit>:<key>:<window>`, kept two windows long.

Counters are kept in Valkey. When Valkey does not answer, a limit with a fallback counts there
instead (the sign-in limits: PostgreSQL); any other limit is relaxed, and the request passes.
"""

import asyncio
from dataclasses import dataclass
from typing import Final, Protocol

# datalab: internal-network — the deployment's Valkey (its errors only)
from valkey.exceptions import ValkeyError

from datalab_common import logs
from datalab_common.clock import Clock
from datalab_common.errors import RateLimitedError

WINDOW_SECONDS: Final = 60
# A store slower than this is treated as not answering (authentication.md, "Rate limit details").
STORE_TIMEOUT_SECONDS: Final = 0.5
log = logs.get_logger(__name__)


class Counter(Protocol):
    """Counts the requests of a window; `KeyValueStore` is one."""

    async def increment(self, name: str, *, ttl_seconds: int) -> int: ...


@dataclass(frozen=True)
class Limit:
    name: str
    per_minute: int


@dataclass(frozen=True)
class Decision:
    """A counted request: whether it may pass, and what the response headers say."""

    limit: int
    remaining: int
    reset_seconds: int

    @property
    def allowed(self) -> bool:
        return self.remaining >= 0

    def headers(self) -> dict[str, str]:
        return {
            "RateLimit-Limit": str(self.limit),
            "RateLimit-Remaining": str(max(self.remaining, 0)),
            "RateLimit-Reset": str(self.reset_seconds),
        }

    def refusal(self) -> RateLimitedError:
        """429 with the seconds to wait until the next window (API conventions, "Errors")."""
        return RateLimitedError(retry_after=self.reset_seconds, headers=self.headers())


class RateLimiter:
    def __init__(self, store: Counter | None, clock: Clock) -> None:
        # Without a store (no Valkey configured), every limit behaves as when Valkey is down.
        self._store = store
        self._clock = clock

    async def count(
        self, limit: Limit, key: str, *, fallback: Counter | None = None
    ) -> Decision | None:
        """Count one request of `key`; None when no counter answers and the limit is relaxed."""
        now = self._clock.now().timestamp()
        window = int(now // WINDOW_SECONDS)
        name = f"{limit.name}:{key}:{window}"
        count = None
        if self._store is not None:
            try:
                async with asyncio.timeout(STORE_TIMEOUT_SECONDS):
                    count = await self._store.increment(name, ttl_seconds=2 * WINDOW_SECONDS)
            except (OSError, ValkeyError) as error:  # TimeoutError is an OSError
                # Only the kind of error: a client's message may name the server's address.
                log.warning(
                    "ratelimit.store_unavailable",
                    "Valkey does not answer",
                    reason=type(error).__name__,
                )
        if count is None and fallback is not None:
            count = await fallback.increment(name, ttl_seconds=2 * WINDOW_SECONDS)
        if count is None:
            return None
        reset = max(1, (window + 1) * WINDOW_SECONDS - int(now))
        return Decision(limit.per_minute, limit.per_minute - count, reset)
