# Dry run

A dry run gives one work package sheet to a fresh agent that has only the repository. The agent
writes no code: it reads the sheet and the documents the sheet lists, and reports every broken
reference, missing value or contradiction that would force it to guess. The specification is then
corrected.

## Status

**Performed once, at the end of M1, on two M2 sheets** (see the record below). It had not been
performed before the validation of phase 8: the sheets of the spikes and of M1 have not been read
by an independent agent.

Consequence for development agents: the first work packages are the real test of the sheets.
Follow the rule of [CLAUDE.md](../../CLAUDE.md) strictly — when a reference is broken or a value
is missing, raise a specification question instead of guessing.

## When it runs

- At the end of each milestone, on two sheets of the next milestone chosen by the project owner
  (acceptance criterion 4 of [WP-M1-25](work-packages/WP-M1-25.md) and its equivalents).
- At any time, on request of the project owner.

## Record

One entry per dry run, newest first: date, sheet, findings (broken references, missing
information, contradictions, unverifiable criteria), and the corrections made.

| Date | Sheet | Findings | Corrections |
|---|---|---|---|
| 2026-12-05 | WP-M2-09, WP-M2-13 (a fresh Opus agent, read-only; sheets chosen by the orchestrator under the owner's delegation) | WP-M2-09: no data path for a recipe Python step; no write path for "refused on write"; guard and planner owned by two sheets; dependencies incomplete; broken S5 and sandbox.md references; contradictory `code.python` parameters; narrow paths. WP-M2-13: capabilities and rules ownership; missing dependency on the expression language and the current-user functions; rule and tag tables not located; sources of the rows query unassigned; cache sizing missing; audit contradiction (`data.read` windows); name resolution for SQL | Applied in the same pull request: plan vocabulary and `Materialise` node (M2-01), file hand-over for Python steps (M2-09, steps.md), validation at generate, preview and publish, the guard moved to M2-09 and reused by M2-13, dependencies and paths corrected, current-user functions added to M2-06, `code.run` for `/query/sql` and the `result_id` source in data-queries.md, tables and grants located in data-model.md, cache configuration, `data.read` windows written by the API service |
| — | — | None recorded yet | — |
