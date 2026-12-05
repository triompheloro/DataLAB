# ADR-0009 — Typed step model with generated code and syntax-tree matching

**Status:** Accepted

## Context

Every graphical action must produce editable code, and edited code must come back into the form when possible (`FR-CODE`).

## Decision

A graphical step is stored as a typed parameter object. Each step type provides a deterministic generator (parameters to code) and a matcher (code to parameters, or no match) working on the syntax tree: SQLGlot for SQL, Python's `ast` module for Python. Code that does not match becomes a code step. Step types are self-contained modules under `steps/`.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Store only code and infer forms | Unreliable; the form could show something different from what runs |
| Store only parameters, code read-only | Violates principle P3 |
| Text templates and regular expressions for matching | Fragile against formatting changes |

## Consequences

A property test per step type guarantees the round trip. The set of matchable edits is deliberately narrow: changing constants, columns and options, not restructuring. Spike S5 verifies reliability.

Spike S5 confirmed the approach with changes ([S5 report](../spikes/S5.md)): matching is tree pattern matching followed by regeneration and comparison of canonical forms, and, for SQL, a gate on the engine's parser (it wrongly accepted none of 300 corpus cases; the tree matcher alone accepted 16 SQL mutants that do not run). Parameter invariants that JSON Schema cannot state live in a `validate(params)` function of the step type. The wording of what matches is in [steps.md](../../05-api/steps.md).
