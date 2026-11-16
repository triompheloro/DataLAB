# ADR-0005 — PostgreSQL for metadata, Valkey for disposable state

**Status:** Accepted

## Context

Metadata needs transactions, constraints and reliable backup. Caches, rate limits and cross-service notifications need speed, not durability.

## Decision

PostgreSQL is the system of record for metadata, documents, jobs and audit. Valkey holds only data that can be lost: result cache, rate-limit counters, pub/sub. Valkey is chosen over Redis because its BSD licence is unambiguous for an AGPL project.

## Alternatives considered

| Alternative | Why not |
|---|---|
| SQLite for metadata | No concurrent writers across services |
| No cache service | Result cache and pub/sub would be reimplemented in PostgreSQL with worse latency |

## Consequences

Backup covers PostgreSQL and files only. Any feature that would need Valkey data to be durable must use PostgreSQL instead.
