# Dry run

A dry run gives one work package sheet to a fresh agent that has only the repository. The agent
writes no code: it reads the sheet and the documents the sheet lists, and reports every broken
reference, missing value or contradiction that would force it to guess. The specification is then
corrected.

## Status

**Not performed before the validation of phase 8.** The project owner validated the backlog
without it. The sheets of the spikes and of M1 have therefore not been read by an independent
agent.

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
| — | — | None recorded yet | — |
