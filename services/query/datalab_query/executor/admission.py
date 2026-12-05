# SPDX-License-Identifier: AGPL-3.0-or-later
"""Admission control (query-engine.md, "Executor"): who starts when a worker is free.

Interactive queries start before refreshes and exports; while an interactive unit waits for
workers, no background work starts. A unit is a group of queries (a dashboard page) that starts
together. A user holds at most `per_user_limit` queries, running or queued; beyond it a call is
refused. The class holds no process: the caller says how many workers are free.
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
    def __init__(self, *, pool_size: int, per_user_limit: int) -> None:
        self._pool_size = pool_size
        self._limit = per_user_limit
        self._interactive: deque[list[Ticket]] = deque()
        self._background: deque[list[Ticket]] = deque()
        self._held: dict[str, Ticket] = {}
        self._count: dict[uuid.UUID, int] = {}

    def enter(self, unit: list[Ticket]) -> None:
        """Queue a unit, or refuse it whole when its user would pass the limit."""
        user = unit[0].user_id
        if self._count.get(user, 0) + len(unit) > self._limit:
            raise TooManyQueriesError("per-user concurrency reached")
        self._count[user] = self._count.get(user, 0) + len(unit)
        for ticket in unit:
            self._held[ticket.query_id] = ticket
        queue = self._interactive if unit[0].priority == "interactive" else self._background
        queue.append(list(unit))

    def admit(self, free: int) -> list[list[Ticket]]:
        """The units that start now, given `free` idle workers."""
        started: list[list[Ticket]] = []
        for queue in (self._interactive, self._background):
            while queue:
                unit = queue[0]
                need = min(len(unit), self._pool_size)
                if free < need:
                    return started  # the head waits; nothing behind it jumps ahead
                queue.popleft()
                free -= need
                started.append(unit[:need])
                if len(unit) > need:
                    queue.appendleft(unit[need:])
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
                        self.leave(query_id)
                        return True
        return False

    def leave(self, query_id: str) -> None:
        """A query finished, failed or was withdrawn: its user slot is free."""
        ticket = self._held.pop(query_id, None)
        if ticket is not None:
            self._count[ticket.user_id] -= 1
