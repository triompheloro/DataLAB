# ADR-0015 — Background jobs queued in PostgreSQL

**Status:** Accepted

## Context

Refreshes, schedules, exports, training and predictions need a durable queue with dependencies, retries and visibility (`FR-WS-060` to `FR-WS-066`). Job creation must be atomic with the metadata change that causes it.

## Decision

Jobs are rows in PostgreSQL, claimed by workers with `SELECT ... FOR UPDATE SKIP LOCKED`, with `LISTEN/NOTIFY` for wake-up. The scheduler is a leader-elected loop in the worker. An existing open-source PostgreSQL-backed queue library is used if it passes the licence check; otherwise the mechanism is small enough to implement directly.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Celery or another broker-based queue | A broker to operate; enqueueing is not transactional with metadata |
| Jobs in Valkey | Not durable |

## Consequences

Throughput is bounded by PostgreSQL, far above DataLab's needs (jobs are few and long). Job state, history and audit are queryable with plain SQL.
