# ADR-0002 — A small set of services, not microservices

**Status:** Accepted

## Context

DataLab has parts with very different needs: request handling, long-lived WebSocket connections, memory-heavy queries, background jobs, and untrusted code. It must still install on one server with one command (`NFR-OPS-001`).

## Decision

Six trusted services (gateway, API, sync, query, worker, launcher) plus sandboxes. A service exists only where isolation of failure, memory, privilege or trust requires it. Business modules live inside the API service with enforced boundaries ([repository.md](../repository.md)).

## Alternatives considered

| Alternative | Why not |
|---|---|
| Single process | A heavy query or a crash would take down sign-in and editing; the container runtime privilege would be held by the web-facing process |
| One service per module | Operational weight and distributed transactions with no benefit at single-server scale |

## Consequences

The query service can be given most of the memory. The launcher's privilege is confined. Splitting the API service later remains possible because module boundaries are enforced.
