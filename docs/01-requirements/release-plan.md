# Release plan

The first release (`R1`) is delivered in eight milestones. Each milestone ends with working,
tested, installable software. Later milestones build on earlier ones; modules inside a milestone
can be developed in parallel.

```mermaid
flowchart LR
    M1[M1 Foundation] --> M2[M2 Connect & Prepare]
    M2 --> M3[M3 Data Model & Dashboards]
    M2 --> M4[M4 Sheets]
    M2 --> M5[M5 Notebooks]
    M5 --> M6[M6 Machine Learning]
    M3 --> M7[M7 Governance]
    M4 --> M7
    M6 --> M7
    M7 --> M8[M8 Hardening & release]
```

| Milestone | Goal | Main requirements | Stories demonstrated |
|---|---|---|---|
| **M1 Foundation** | Sign in, workspaces, roles, empty application shell, simultaneous-editing layer, sandbox for user code, install by one command, continuous integration | `FR-WS-001`…`-008`, `-020`…`-024`, `-030`…`-032`; `FR-NAV`; `FR-COLLAB-001`…`-006`; `FR-VER-001`…`-004`; `NFR-SEC-001`…`-010`, `-020`…`-022`; `NFR-OPS-001`…`-004` | US-011 (install part) |
| **M2 Connect & Prepare** | From file or database to a refreshed dataset, with graphical steps and editable code | `FR-PREP` (all R1); `FR-CODE`; `FR-EXPR-001`…`-004`, `-006`, `-009`, `-010`; `FR-LIN-001`…`-003` | US-002, US-010 (refresh part) |
| **M3 Data Model & Dashboards** | Relationships, measures, interactive dashboards, publishing and sharing | `FR-MODEL` (all R1); `FR-EXPR-005`, `-007`, `-008`, `-012`; `FR-DASH` (all R1) | US-001, US-003 (dashboard part) |
| **M4 Sheets** | Free grid with formulas, dataset views, pivot tables, Excel import and export | `FR-SHEET` (all R1) | US-004, US-003 (sheet part) |
| **M5 Notebooks** | Code, SQL and graphical cells; shared kernel; environments | `FR-NB` (all R1 except `-026`); `FR-COLLAB-007` | US-005, US-003 (notebook part) |
| **M6 Machine Learning** | Preprocessing, training jobs, GPU, tracking, registry, batch prediction | `FR-ML` (all R1); `FR-NB-026`, `-049` | US-006, US-007 |
| **M7 Governance** | Row-level security on every path, fine permissions, audit, schedules, comments, quotas, administration area, API completeness | `FR-WS-025`…`-026`, `-033`…`-037`, `-040`…`-046`, `-050`…`-055`, `-060`…`-066`, `-080`…`-084`; `FR-COLLAB-008`…`-010`; `FR-VER-005` | US-008, US-009, US-010, US-012 |
| **M8 Hardening & release** | Performance targets, accessibility audit, security review, backup and upgrade tests, offline install, documentation, French translation | `NFR-PERF` (all); `NFR-REL`; `NFR-USE`; `NFR-SEC-030`…`-035`; `NFR-OPS-002`, `-005`…`-008` | US-011, all stories re-run |

## Rules that apply from M1

Some requirements cannot be added at the end. They are enforced in every milestone:

- Server-side authorisation on every request (`FR-WS-030`), with the row-level security hook present
  in the query path from M2 even though rules are only configurable in M7.
- User code only ever runs in the sandbox (`NFR-SEC-020`).
- Audit events are emitted by every new feature (`FR-WS-050`); the consultation screen comes in M7.
- Every document type is built on the simultaneous-editing layer (`FR-COLLAB`).
- All interface text goes through translation files (`NFR-USE-004`).
- Accessibility (`NFR-USE-002`) and keyboard access (`FR-NAV-008`) are checked per screen.
- Tests cite requirement identifiers (`NFR-MNT-002`).

## After R1

`R2` requirements are not scheduled. Candidates for the first follow-up release, in proposed order:
maps (`FR-DASH-025`), email delivery and alerts (`FR-DASH-067`), more connectors (`FR-PREP-012`),
automated model search (`FR-ML-037`), real-time model serving (`FR-ML-089`), Helm chart
(`NFR-OPS-007`), graphical deep learning beyond tabular data (`FR-ML-038`).
