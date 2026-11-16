# WP-S2 — Spike: sheet of 5 million cells as a CRDT document

| | |
|---|---|
| Milestone | Spikes |
| Depends on | WP-M1-02 |
| Core area (tests first) | No — disposable code |
| Sensitive paths | Yes — may change ADR-0007 |

## Goal
Know whether a free-grid sheet of 5 million filled cells can be a shared document on the chosen
CRDT library with acceptable load time, memory and edit latency, and which document structure
makes it so.

## Requirements covered
None delivered. Verifies the feasibility of `FR-SHEET-003`, `FR-COLLAB-002`, `NFR-PERF-012`,
`NFR-PERF-002`.

## Read first
- [collaboration.md](../../02-architecture/collaboration.md) — "Model", "Document structure",
  "Sync service", "Sheets: where calculation happens".
- [ADR-0007](../../02-architecture/adr/0007-crdt-collaboration.md).
- [file-format.md](../../05-api/file-format.md) — "Sheet".
- [realtime.md](../../05-api/realtime.md) — "Document sync".
- [roadmap README](../README.md) — "Spikes".

## Scope
- Candidate structures for the cell store described in collaboration.md (for example one map per
  tab keyed by cell, maps chunked by row block, cells outside the CRDT with only operations
  shared), each built with 5 million filled cells of realistic mix (numbers, text, formulas).
- For each: size of the encoded document, time to load in a browser and in the Rust library,
  memory in both, time to apply one edit and to produce and apply its update, size of the update,
  growth after 100,000 edits and after compaction.
- Ten simulated editors typing in the same tab through a minimal relay: latency from one editor's
  edit to its arrival at the others.
- Partial loading: can a client open the document and edit after loading only part of it?
- The report.

## Out of scope
- Formula recalculation (WP-M4-01); only storage and synchronisation of cells are measured.
- The real sync service (WP-M1-20).

## Allowed paths
`spikes/S2/`, `docs/02-architecture/spikes/S2.md`, `docs/07-roadmap/backlog.md` (status).

## Contracts
None.

## Acceptance criteria
1. The report compares the candidate structures on every measure above, on stated hardware and
   browser versions.
2. It states whether "open under 2 s" and "edit visible to others under 1 s with 10 editors" are
   met, and with which structure.
3. It recommends one structure, with the limits at which it stops working, or concludes that none
   works and proposes the change to ADR-0007 as a diff in the report.
4. It states the consequence for the sheet file format and for the 5-million-cell limit.

## Tests expected
- None beyond reproducible measurement scripts with fixed seeds.

## Notes
- The result fixes the document structure used by WP-M1-19 for large collections in general, so
  this spike runs before it.
