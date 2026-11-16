# ADR-0014 — Security context and plan-level enforcement of data access

**Status:** Accepted

## Context

Row-level security must hold on every path (`FR-WS-042`), including user SQL and code in notebooks.

## Decision

The API service builds a security context for every request. The query service accepts no request without one, is the only reader of data, and applies row-level security and column masking by rewriting dataset scans in the relational plan before SQL generation. Result cache keys are derived from the secured plan.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Filter in each module | One forgotten path leaks data |
| Database views per user | Does not fit file-based extracts and explodes with attribute-based rules |
| Text rewriting of SQL | Bypassable |

## Consequences

Sandboxes can never read extract files directly, which costs a copy when loading data into a notebook; Arrow streaming keeps this acceptable. An automated authorisation matrix tests every endpoint and access path.
