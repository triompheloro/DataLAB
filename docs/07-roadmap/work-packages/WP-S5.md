# WP-S5 — Spike: code-to-form round trip of graphical steps

| | |
|---|---|
| Milestone | Spikes |
| Depends on | WP-M1-02 |
| Core area (tests first) | Yes — the hand-edit corpus is written first and is kept |
| Sensitive paths | Yes — may change ADR-0009 |

## Goal
Know whether edited code can be reliably recognised as a graphical step again (principle P3),
for SQL and for Python, and which matching technique the step framework should use.

## Requirements covered
None delivered. Verifies the feasibility of `FR-CODE-002`, `-003`, `-005`, `-006`.

## Read first
- [steps.md](../../05-api/steps.md) — "Step", "Step type definition", "Generation and matching",
  "Code steps".
- [query-engine.md](../../02-architecture/query-engine.md) — "Step model and generated code".
- [ADR-0009](../../02-architecture/adr/0009-step-model-and-code-round-trip.md).
- [information-architecture.md](../../03-ux/information-architecture.md) — "Form / code switch".
- [user-flows.md](../../03-ux/user-flows.md) — "Graphical step and code step".
- [roadmap README](../README.md) — "Spikes".

## Scope
- Six representative step types, chosen to cover the difficult shapes: a filter with a compound
  condition, a group-and-aggregate, a join with several keys, a pivot (SQL); an imputation and a
  model-training step (Python, pandas form).
- For each: a generator from parameters to code, and a matcher from code to parameters, built
  with at least two techniques (for example syntax-tree pattern matching versus normalise-and-
  compare) so they can be compared.
- A corpus of 50 hand edits per step type, written before the matchers, each labelled with the
  expected outcome: still this step with these parameters, or no longer this step. Edits include
  reformatting, comments, reordered clauses, renamed aliases, changed literals, added
  conditions, and semantically different rewrites. The corpus is kept.
- Measurement: round trip of generated code; classification accuracy on the corpus; the cases
  wrongly accepted (most serious: the form would show something the code does not do).
- The report.

## Out of scope
- The production step framework (WP-M2-09) and the full catalogue.
- Polars generation.

## Allowed paths
`spikes/S5/`, `docs/02-architecture/spikes/S5.md`, `docs/07-roadmap/backlog.md` (status).

## Contracts
None introduced. Proposed changes to the step type definition are written as a diff in the report.

## Acceptance criteria
1. Generated code of every step type round-trips to identical parameters, for 100 generated
   parameter sets per type.
2. The report gives, per technique and step type, correct, wrongly rejected and wrongly accepted
   counts on the corpus.
3. No technique is recommended that wrongly accepts any corpus case; if none achieves this, the
   verdict is not *confirmed*.
4. The report recommends one technique and the rules a step type author must follow, or proposes
   a narrower promise for `FR-CODE-005` as a specification question.

## Tests expected
- The corpus as data files plus a runner; property test of the round trip, citing `FR-CODE-002`,
  `-005`.

## Notes
- A wrongly rejected edit is a usability cost (the step becomes a code step after confirmation);
  a wrongly accepted edit is a correctness defect. They are not weighed equally.
