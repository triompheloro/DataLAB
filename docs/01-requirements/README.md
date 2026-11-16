# Requirements

This folder states what DataLab must do (functional requirements) and how well it must do it
(non-functional requirements). Vocabulary follows the [glossary](../00-vision/glossary.md).

## Documents

| Document | Prefix | Content |
|---|---|---|
| [use-cases.md](use-cases.md) | — | Actors and use-case diagrams |
| [fr-00-platform.md](fr-00-platform.md) | `FR-CODE`, `FR-EXPR`, `FR-COLLAB`, `FR-VER`, `FR-LIN`, `FR-NAV` | Requirements shared by all modules |
| [fr-01-connect-prepare.md](fr-01-connect-prepare.md) | `FR-PREP` | Connections, recipes, datasets, refresh |
| [fr-02-data-model.md](fr-02-data-model.md) | `FR-MODEL` | Relationships, calculated columns, measures |
| [fr-03-sheets.md](fr-03-sheets.md) | `FR-SHEET` | Spreadsheet grid, formulas, pivot tables |
| [fr-04-dashboards.md](fr-04-dashboards.md) | `FR-DASH` | Visuals, filters, sharing, export |
| [fr-05-notebooks.md](fr-05-notebooks.md) | `FR-NB` | Cells, kernels, graphical cells |
| [fr-06-machine-learning.md](fr-06-machine-learning.md) | `FR-ML` | Preprocessing, training, tracking, registry, prediction |
| [fr-07-workspace-admin.md](fr-07-workspace-admin.md) | `FR-WS` | Accounts, workspaces, permissions, audit, schedules |
| [nfr.md](nfr.md) | `NFR-*` | Performance, security, reliability, usability, operations |
| [user-stories.md](user-stories.md) | `US-nnn` | End-to-end stories with acceptance criteria |
| [release-plan.md](release-plan.md) | `M1`…`M8` | Order in which requirements are delivered |

## Conventions

- **Identifier:** `FR-<AREA>-nnn` or `NFR-<AREA>-nnn`. Identifiers are never renumbered or reused.
  A withdrawn requirement keeps its line, marked "Withdrawn".
- **Wording:** each requirement is one testable statement about the system or about what a user can do.
- **Release column:**
  - `R1` — first release. Development agents implement these.
  - `R2` — planned later. Not implemented in R1, but the R1 design must not block it.
- **Milestone:** R1 requirements are grouped into milestones in [release-plan.md](release-plan.md).
- **Traceability:** screens, architecture components, tests and work packages cite the identifiers
  they cover.

## Decisions recorded in this phase

| Topic | Decision |
|---|---|
| Expression language | An Excel-like language is the default for sheet formulas, calculated columns and measures. The author of a calculated column or a measure can instead write it in Python (pandas style) or SQL. See `FR-EXPR`. |
| Graphical machine learning | Tabular data only in R1 |
| Data volume | Interactive response on datasets of 100 million rows on the reference server. See `NFR-PERF`. |
| Collaboration | Simultaneous editing by several users in R1, in every document type. See `FR-COLLAB`. |
