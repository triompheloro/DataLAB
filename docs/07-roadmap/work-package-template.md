# Work package template

Every sheet in [work-packages/](work-packages/) has exactly these sections, in this order. A sheet
tells an agent **what** to deliver and **where the rules are**; it never repeats the specification
and never contains implementation code.

## The form

```markdown
# WP-M1-07 — Short title in the imperative

| | |
|---|---|
| Milestone | M1 Foundation |
| Depends on | WP-M1-04, WP-M1-06 |
| Core area (tests first) | Yes — authentication / No |
| Sensitive paths | Yes — project owner review / No |

## Goal
Two or three sentences: what exists after this work package that did not exist before, seen from
a user or from the next work package.

## Requirements covered
Identifiers, each with the part of it this work package delivers when it is not the whole.

## Read first
The documents and sections that define the behaviour. Reading them is part of the work.

## Scope
What to build, as a list of deliverables in words.

## Out of scope
What a reader might expect here and is delivered elsewhere, with the work package that does it.

## Allowed paths
The directories this work package may create or change. Anything else needs a specification
question.

## Contracts
Endpoints, events, schemas, configuration variables, tables and commands that this work package
introduces or changes, by reference to the contract documents.

## Acceptance criteria
Numbered, observable, each verifiable by a test. Written as outcomes, not as steps.

## Tests expected
Kinds of tests and what they must prove, with the identifiers they cite.

## Notes
Known traps, decisions already taken, links to spikes. Optional.
```

## Rules for writing a sheet

1. **One outcome.** If the goal needs "and" twice, it is two work packages.
2. **Requirements are cited, not copied.** When only part of a requirement is delivered, the sheet
   says which part and which work package completes it.
3. **Every acceptance criterion is testable** by an automated test, and names what is observed
   ("a viewer receives 403 and an audit entry is written"), never how it is coded.
4. **Read-first lists are complete.** An agent starting from the repository alone must find every
   rule it needs through `CLAUDE.md`, the sheet and the documents the sheet lists.
5. **Allowed paths are narrow.** They are the mechanism that keeps a change reviewable.
6. **No design decisions hidden in a sheet.** A decision belongs in the specification or a
   decision record; the sheet points to it.
7. **Dependencies are real.** A work package depends on another only if it cannot be tested
   without it.
8. **The definition of done is not repeated.** It always applies in full
   ([definition-of-done.md](../06-quality/definition-of-done.md)).

## Writing the sheets of the next milestone

The last work package of each milestone writes the sheets of the next one. It:

1. reads the milestone report and the specification questions answered during the milestone;
2. revises the list of the next milestone in [backlog.md](backlog.md) — split, merge, reorder;
3. writes one sheet per work package from this template;
4. updates [traceability.md](traceability.md) so that every requirement of the next milestone
   points to a work package that has a sheet;
5. is reviewed by the project owner, like any change to `docs/`.
