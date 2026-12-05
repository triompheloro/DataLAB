# SPDX-License-Identifier: AGPL-3.0-or-later
"""Admission control (query-engine.md, "Executor"): who starts when a worker is free.

Interactive queries start before refreshes and exports; while an interactive unit waits for free
workers, no background work starts. A unit is a group of queries (a dashboard page) that starts
together, in parts when it is larger than the pool or than what its user may still run. A user
runs at most `per_user_limit` queries at once; a user at that limit does not hold up others. The
queries a user has waiting are capped separately by `queue_limit`; beyond it a call is refused
whole. The class holds no process: the caller says how many workers are free.
"""

import uuid
from collections import deque
from dataclasses import dataclass
from typing import Literal

from datalab_query.executor.errors import TooManyQueriesError

Priority = Literal["interactive", "refresh", "export"]


@dataclass(frozen=True, slots=True)
class Ticket:
    query_id: str
    user_id: uuid.UUID
    priority: Priority


class Admission:
    def __init__(self, *, pool_size: int, per_user_limit: int, queue_limit: int) -> None:
        self._pool_size = pool_size
        self._limit = per_user_limit
        self._queue_limit = queue_limit
        self._interactive: deque[list[Ticket]] = deque()
        self._background: deque[list[Ticket]] = deque()
        self._held: dict[str, Ticket] = {}
        self._running: set[str] = set()
        self._split: set[int] = set()  # units already started in part
        self._queued: dict[uuid.UUID, int] = {}
        self._running_count: dict[uuid.UUID, int] = {}

    def enter(self, unit: list[Ticket]) -> None:
        """Queue a unit, or refuse it whole when its user would pass the queue cap."""
        user = unit[0].user_id
        if self._queued.get(user, 0) + len(unit) > self._queue_limit:
            raise TooManyQueriesError("per-user queue limit reached")
        self._queued[user] = self._queued.get(user, 0) + len(unit)
        for ticket in unit:
            self._held[ticket.query_id] = ticket
        queue = self._interactive if unit[0].priority == "interactive" else self._background
        queue.append(list(unit))

    def admit(self, free: int) -> list[list[Ticket]]:
        """The units (or parts of units) that start now, given `free` idle workers."""
        started: list[list[Ticket]] = []
        for queue in (self._interactive, self._background):
            blocked = False
            for unit in list(queue):
                user = unit[0].user_id
                whole = min(len(unit), self._pool_size, self._limit)
                remaining = self._limit - self._running_count.get(user, 0)
                # A unit that fits starts whole or waits; a larger one runs in parts.
                whole_unit = len(unit) == whole and id(unit) not in self._split
                part = whole if whole_unit else min(whole, remaining)
                if part < 1 or remaining < part:
                    continue  # this user is at its limit; others behind may start
                if free < part:
                    blocked = True  # the head waits for workers; nothing behind it jumps ahead
                    break
                free -= part
                chosen = unit[:part]
                del unit[:part]
                if unit:
                    self._split.add(id(unit))
                else:
                    queue.remove(unit)
                    self._split.discard(id(unit))
                for ticket in chosen:
                    self._running.add(ticket.query_id)
                    self._queued[user] -= 1
                    self._running_count[user] = self._running_count.get(user, 0) + 1
                started.append(chosen)
            if blocked:
                break
        return started

    def withdraw(self, query_id: str) -> bool:
        """Remove a queued query; False when it already started (or is unknown)."""
        for queue in (self._interactive, self._background):
            for unit in queue:
                for ticket in unit:
                    if ticket.query_id == query_id:
                        unit.remove(ticket)
                        if not unit:
                            queue.remove(unit)
                            self._split.discard(id(unit))
                        self.leave(query_id)
                        return True
        return False

    def leave(self, query_id: str) -> None:
        """A query finished, failed or was withdrawn: its slot is free."""
        ticket = self._held.pop(query_id, None)
        if ticket is None:
            return
        if query_id in self._running:
            self._running.discard(query_id)
            self._running_count[ticket.user_id] -= 1
        else:
            self._queued[ticket.user_id] -= 1
