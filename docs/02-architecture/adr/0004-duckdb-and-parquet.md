# ADR-0004 — DuckDB and Parquet as the analytical engine

**Status:** Accepted

## Context

Interactive response is required on datasets of 100 million rows on one server (`NFR-PERF`), with offline single-command installation.

## Decision

Extracts are immutable Parquet files. Queries are executed by DuckDB embedded in the query service's worker processes. Data moves between components as Apache Arrow.

## Alternatives considered

| Alternative | Why not |
|---|---|
| ClickHouse | A further stateful service to operate, secure and back up; distribution is not needed in R1 |
| PostgreSQL only | Row storage is too slow for aggregation at this volume |
| Polars as the engine | Excellent dataframe library, but the engine must also run user SQL and dialect-independent plans; Polars is kept for use inside notebooks |

## Consequences

One machine is the scaling limit of R1; this is accepted (see the scope document). The storage interface and immutable files keep the door open to object storage and several query nodes. Spike S1 verifies the performance targets before dependent work starts.
