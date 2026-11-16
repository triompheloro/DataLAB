# ADR-0001 — Record architecture decisions

**Status:** Accepted

## Context

Development agents and contributors need to know why the system is built the way it is, and must not silently undo a choice.

## Decision

Every significant architectural choice is recorded as a numbered file in this folder with: status, context, decision, alternatives considered, consequences. A record is never edited to change its decision; a new record supersedes it and both are cross-linked.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Decisions only in code or chat | Not discoverable; agents would re-decide inconsistently |

## Consequences

Work packages cite the records they rely on. Changing a decision requires a new record approved by the project owner.
