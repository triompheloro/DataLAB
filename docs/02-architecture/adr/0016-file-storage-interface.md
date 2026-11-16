# ADR-0016 — Immutable files on a local volume behind a storage interface

**Status:** Accepted

## Context

Extracts, uploads, models and outputs are large. R1 targets one server; later releases may use object storage.

## Decision

Bulk data is written once to a mounted volume through a storage interface (`put`, `get`, `list`, `delete`, `link`). Files are never modified in place. A second implementation for S3-compatible storage is planned for R2.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Bundle an object storage server in R1 | Another service to operate for no single-server benefit |
| Store bulk data in PostgreSQL | Wrong tool for multi-gigabyte columnar files |

## Consequences

Immutability makes atomic refresh, version pinning, caching and consistent backup simple. DuckDB reads Parquet directly from the volume.
