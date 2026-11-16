# ADR-0007 — CRDT documents for simultaneous editing

**Status:** Accepted

## Context

Simultaneous editing is required in R1 for every document type, with offline tolerance (`FR-COLLAB`).

## Decision

Every document is a Yjs CRDT, synchronised by a Rust sync service using yrs. Readers and services use materialised JSON of published versions, never the CRDT. Details in [collaboration.md](../collaboration.md).

## Alternatives considered

| Alternative | Why not |
|---|---|
| Operational transformation | Needs a central transformation server and bespoke transforms for each document structure |
| Locking | Rejected by the project owner |
| Last-write-wins on whole documents | Loses work |

## Consequences

There is no classic save endpoint; all editors are built on the document store from the first milestone. Document schemas must be designed for concurrent edits. Large sheets need block-wise loading; spike S2 verifies it.
