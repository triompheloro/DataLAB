# ADR-0012 — Experiment tracking and model registry built into DataLab

**Status:** Accepted

## Context

Runs, metrics and models must obey DataLab's permissions, audit, lineage and dataset versions (`FR-ML-060` to `FR-ML-087`).

## Decision

Tracking and registry are tables and endpoints of the API service, with a client library whose logging calls resemble those data scientists already know. No separate tracking server is deployed.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Deploy an MLflow server | A second permission model and store to keep consistent with workspaces, row-level security and audit; another service to operate |

## Consequences

More to build, but one security model. An import path for models trained elsewhere is provided (`FR-ML-086`); a compatible logging endpoint may be added later as an adapter.
