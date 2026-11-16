# Roadmap and backlog

How the specification becomes software: an ordered list of work packages, each small enough for
one development agent to complete in one session, each traceable to the requirements it delivers.

## Documents

| Document | Content |
|---|---|
| [backlog.md](backlog.md) | Every work package of R1, in execution order, with requirements and dependencies |
| [work-package-template.md](work-package-template.md) | The fixed form of a work package sheet, and how to write one |
| [work-packages/](work-packages/) | The full sheets: technical spikes S1–S5 and milestone M1 |
| [traceability.md](traceability.md) | Every R1 requirement linked to its screen, component and work package |
| [dry-run.md](dry-run.md) | What a dry run is, when it runs, and its record (none performed before validation) |

## Scoping decisions

| Topic | Decision | Consequence |
|---|---|---|
| Level of detail | **All work packages listed; full sheets for the spikes and M1** | The sheets of milestone M(n+1) are written at the end of milestone M(n), as its last work package, using what was learnt. A listed work package without a sheet must not be started |
| Execution | **One agent at a time** | The backlog is a single ordered list. The next work package is always the first one not done. Dependencies are still recorded, so the order can be changed deliberately and parallel work can be introduced later |
| Dry run | **A fresh agent reads one sheet and reports what it would have to guess, without writing code** | Not performed before validation, by decision of the project owner; it runs at the end of each milestone ([dry-run.md](dry-run.md)) |

## How the backlog is executed

```mermaid
flowchart TD
    N[Take the first work package<br/>with status 'ready'] --> R[Read CLAUDE.md, the sheet,<br/>and every document it lists]
    R --> Q{Something wrong,<br/>contradictory or missing<br/>in the specification?}
    Q -->|yes| SQ[Specification question<br/>review.md]
    SQ --> R
    Q -->|no| I[Implement on branch wp/…<br/>tests first in core areas]
    I --> C[just check]
    C --> PR[Pull request with the<br/>definition-of-done checklist]
    PR --> RV[Reviewer agent,<br/>project owner on sensitive paths]
    RV -->|changes| I
    RV -->|approved| M[Merge; set status 'done'<br/>in backlog.md]
    M --> N
```

## Work package identifiers and status

- Identifiers: `WP-S<n>` for spikes, `WP-M<milestone>-<nn>` for the rest. An identifier is never
  reused; a withdrawn work package stays in the list marked `withdrawn` with the reason.
- Status, kept in [backlog.md](backlog.md): `listed` (no sheet yet) → `ready` (sheet written, all
  dependencies done) → `in progress` → `in review` → `done`. Also `blocked` (waiting for a
  specification answer; the issue number is noted).
- The status is changed by the pull request that does the work: `in progress` in its first
  commit, `done` in the merged commit.

## Size of a work package

A work package fits one agent session and one reviewable pull request (about 800 changed lines,
[conventions.md](../06-quality/conventions.md)). When an agent finds that a work package is too
large, it does not deliver half of it: it proposes a split as a specification question, and the
backlog is updated first.

## Spikes

The five technical risks of the [architecture](../02-architecture/README.md) are tested before the
product code that depends on them. A spike:

- lives in `spikes/<id>/`, outside the product workspaces; its code is disposable, exempt from
  coverage thresholds, never imported by product code, and deleted when M1 is accepted;
- delivers a **report** in `docs/02-architecture/spikes/<id>.md`: what was measured, how, on what
  hardware, the numbers, and a verdict — *confirmed*, *confirmed with changes*, or *refuted*;
- ends with a decision by the project owner. A verdict other than *confirmed* changes the
  decision record concerned and the work packages that depend on it **before** they start.

Spikes S1 and S4 need hardware that hosted runners do not provide (the reference server, a GPU);
they run on the project owner's machine and the report states the hardware exactly.

## Milestones

The milestones, their goals and their requirements are fixed in the
[release plan](../01-requirements/release-plan.md). Each ends with the milestone checklist of the
[definition of done](../06-quality/definition-of-done.md) and the project owner's acceptance.

| Milestone | Work packages | Version |
|---|---|---|
| Spikes | 5 | — |
| M1 Foundation | 25 | 0.1 |
| M2 Connect & Prepare | 23 | 0.2 |
| M3 Data Model & Dashboards | 21 | 0.3 |
| M4 Sheets | 17 | 0.4 |
| M5 Notebooks | 16 | 0.5 |
| M6 Machine Learning | 16 | 0.6 |
| M7 Governance | 19 | 0.7 |
| M8 Hardening & release | 12 | 1.0.0 |

The counts for M2–M8 are estimates fixed when their sheets are written; splitting or merging
listed work packages at that moment is expected.
