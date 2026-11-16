# ADR-0017 — Docker Compose on one server for R1

**Status:** Accepted

## Context

Installation must be one command, work offline, and suit small teams (`NFR-OPS-001`, `NFR-OPS-002`).

## Decision

R1 ships a Compose stack and an operator command-line tool for install, upgrade, backup and restore. Caddy terminates TLS and serves the web application. A Helm chart for Kubernetes follows in R2 using the same images.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Kubernetes only | Too heavy for the primary audience of R1 |
| Native packages without containers | Sandboxing already requires a container runtime; many more platform combinations to support |

## Consequences

High availability is out of scope for R1 (`NFR-REL-008`). The launcher is the one component with a deployment-specific implementation.
