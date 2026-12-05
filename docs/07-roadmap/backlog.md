# Backlog

Every work package of R1, in execution order. One agent works at a time: the next work package is
the first one below that is not `done`. Sheets exist for the spikes, M1 and M2
([work-packages/](work-packages/)); a row with a sheet is `ready`, and the order of the rows makes its dependencies done by the time it is reached; the others are `listed` and get their sheet at the end of the
previous milestone ([work-package-template.md](work-package-template.md)).

Requirement ranges written `FR-<AREA>-001…-004` include both ends and only requirements of release R1.

## Order between milestones

```mermaid
flowchart LR
    B[WP-M1-01, -02<br/>repository and CI] --> S[Spikes S1–S5]
    S --> M1[M1 Foundation]
    M1 --> M2[M2 Connect & Prepare]
    M2 --> M3[M3 Data Model & Dashboards]
    M3 --> M4[M4 Sheets]
    M4 --> M5[M5 Notebooks]
    M5 --> M6[M6 Machine Learning]
    M6 --> M7[M7 Governance]
    M7 --> M8[M8 Hardening & release]
```

The [release plan](../01-requirements/release-plan.md) allows M3, M4 and M5 in parallel after M2.
With one agent they run in the order M3, M4, M5: dashboards complete the first user story
(US-001), sheets reuse the chart renderer of M3, notebooks reuse both.

## Spikes

Run after WP-M1-02. Each produces a report and a verdict ([README.md](README.md)).

| ID | Title | Verifies | Decision record | Status |
|---|---|---|---|---|
| [WP-S1](work-packages/WP-S1.md) | DuckDB at 100 million rows with 20 concurrent users | `NFR-PERF-003`, `-004`, `-013` | ADR-0004 | done |
| [WP-S2](work-packages/WP-S2.md) | Sheet of 5 million cells as a CRDT document | `FR-SHEET-003`, `NFR-PERF-012` | ADR-0007 | done |
| [WP-S3](work-packages/WP-S3.md) | Expression language to SQL, including filter modification | `FR-EXPR-005`, `-006` | ADR-0008 | done |
| [WP-S4](work-packages/WP-S4.md) | GPU training inside the sandbox | `NFR-SEC-020`, `FR-ML-045` | ADR-0010 | done |
| [WP-S5](work-packages/WP-S5.md) | Code-to-form round trip of graphical steps | `FR-CODE-002`, `-005`, `-006` | ADR-0009 | done |

## M1 — Foundation

Rows are in execution order; the number in an identifier is only a name (the secrets envelope and
the audit writer, 09 and 10, run before sign-in, 06 to 08, which emits audit events).

| ID | Title | Requirements | Depends on | Status |
|---|---|---|---|---|
| [WP-M1-01](work-packages/WP-M1-01.md) | Create the repository skeleton and toolchains | `NFR-MNT-001`, `-004` | — | done |
| [WP-M1-02](work-packages/WP-M1-02.md) | Set up continuous integration and repository checks | `NFR-MNT-001` (licence check), `-002`, `-004`, `-008`, `NFR-SEC-030` (pin, scan) | M1-01 | done |
| [WP-M1-03](work-packages/WP-M1-03.md) | Build the common service library | `NFR-OPS-003`, `-004`, `-005` (correlation identifier), `NFR-REL-007` | M1-02 | done |
| [WP-M1-04](work-packages/WP-M1-04.md) | Create the metadata database foundation | `NFR-SEC-008` (parameterised queries) | M1-03 | done |
| [WP-M1-05](work-packages/WP-M1-05.md) | Deploy the stack with one command behind the gateway | `NFR-OPS-001`, `NFR-SEC-001`, `-032`, `-035`, `-036` | M1-03 | done |
| [WP-M1-09](work-packages/WP-M1-09.md) | Implement the secrets envelope and key rotation | `NFR-SEC-002` | M1-04 | done |
| [WP-M1-10](work-packages/WP-M1-10.md) | Implement the audit log writer and its hash chain | `FR-WS-050` (mechanism), `-051`, `-052` | M1-04, M1-09 | done |
| [WP-M1-06](work-packages/WP-M1-06.md) | Package the identity server | `FR-WS-001` (realm), `-002`, `-003`, `-004`, `-008`, `NFR-SEC-003` (passwords) | M1-05 | done |
| [WP-M1-07](work-packages/WP-M1-07.md) | Implement sign-in, sessions and request forgery protection | `FR-WS-001`, `-005`, `-006`, `-024` (creation) | M1-04, M1-06, M1-10 | done |
| [WP-M1-08](work-packages/WP-M1-08.md) | Add personal API tokens and rate limits | `FR-WS-007`, `-021` (tokens end), `NFR-SEC-003` (tokens) | M1-07 | done |
| [WP-M1-11](work-packages/WP-M1-11.md) | Implement the authorisation core | `FR-WS-030`, `-031`, `-032`, `NFR-SEC-004` (requests), `-041` (no implicit access) | M1-07, M1-08, M1-10 | done |
| [WP-M1-12](work-packages/WP-M1-12.md) | Manage users, groups, workspaces and members | `FR-WS-020`…`-024`, `FR-NB-046` (storage) | M1-11 | done |
| [WP-M1-13](work-packages/WP-M1-13.md) | Build the catalogue: folders, objects, search, recycle bin | `FR-NAV-001`…`-005`, `FR-VER-004`, `FR-WS-032` (grants API) | M1-12 | done |
| [WP-M1-14](work-packages/WP-M1-14.md) | Harden the API surface and the browser policy | `NFR-SEC-006`, `-008`, `-010` (sanitiser), `-022`, `FR-WS-082` (no outside resource) | M1-07 | done |
| [WP-M1-15](work-packages/WP-M1-15.md) | Build the design system package | `FR-NAV-007`, `-008` (components), `NFR-USE-002` (components), `-005` | M1-02 | done |
| [WP-M1-16](work-packages/WP-M1-16.md) | Build the application shell | `FR-NAV-006`, `-007`, `-008`, `NFR-USE-004`, `-007`, `NFR-REL-007` (display) | M1-07, M1-14, M1-15 | done |
| [WP-M1-26](work-packages/WP-M1-26.md) | Deliver server events to the browser | transport of realtime.md "Server events" (for `FR-NAV-002` live) | M1-11, M1-13 | done |
| [WP-M1-27](work-packages/WP-M1-27.md) | Publish the catalogue's server events | events for `FR-NAV-002` (live browser), `FR-VER-004` | M1-26 | done |
| [WP-M1-28](work-packages/WP-M1-28.md) | End the identity server's session at sign-out | `FR-WS-005` (sign-out completed), `T-NET-09` | M1-07, M1-16, M1-26 | done |
| [WP-M1-17](work-packages/WP-M1-17.md) | Build the workspace browser | `FR-NAV-002`, `-004`, `-005` (screen) | M1-13, M1-16, M1-27 | done |
| [WP-M1-29](work-packages/WP-M1-29.md) | Build the home page and search | `FR-NAV-001`, `-003` (screens) | M1-13, M1-16, M1-17 | done |
| [WP-M1-30](work-packages/WP-M1-30.md) | Build user settings | `FR-WS-005`, `-007`, `FR-NAV-006`, `-007` (screens) | M1-08, M1-16 | done |
| [WP-M1-31](work-packages/WP-M1-31.md) | Build workspace settings, the recycle bin and workspace creation | `FR-VER-004` (screen) | M1-13, M1-17, M1-29 | done |
| [WP-M1-18](work-packages/WP-M1-18.md) | Build workspace members and the share dialog | `FR-WS-023`, `-032` (screens) | M1-17, M1-31 | done |
| [WP-M1-32](work-packages/WP-M1-32.md) | Serve the platform settings and the list of workspaces | `FR-WS-022` (setting) | M1-12, M1-13 | done |
| [WP-M1-34](work-packages/WP-M1-34.md) | Serve user details and group members for administration (#132) | `FR-WS-020`, `-021` (server) | M1-12 | done |
| [WP-M1-33](work-packages/WP-M1-33.md) | Build the administration area and its Users section | `FR-WS-020`, `-021` (screens) | M1-18, M1-32, M1-34 | done |
| [WP-M1-36](work-packages/WP-M1-36.md) | Build the Groups and Workspaces sections of the administration area | `FR-WS-020`, `-022` (screens) | M1-33 | done |
| [WP-M1-19](work-packages/WP-M1-19.md) | Build the document core | `FR-COLLAB-003`, `NFR-MNT-006` (versioning mechanism) | M1-02; S2 | done |
| [WP-M1-35](work-packages/WP-M1-35.md) | Bind the document core to Python and WebAssembly | `FR-COLLAB-003` (across runtimes) | M1-19 | done |
| [WP-M1-37](work-packages/WP-M1-37.md) | Serve documents and document tokens (#158) | `FR-COLLAB-001` (tokens), `FR-WS-030` (document tokens) | M1-11, M1-13, M1-35 | done |
| [WP-M1-20](work-packages/WP-M1-20.md) | Build the sync service | `FR-COLLAB-001`, `-002`, `-004` (transport), `NFR-REL-001` | M1-19, M1-37 | done |
| [WP-M1-38](work-packages/WP-M1-38.md) | Deploy the sync service (#158) | `FR-COLLAB-002` (timed through the stack), `NFR-REL-001` (container killed) | M1-20, M1-37 | done |
| [WP-M1-21](work-packages/WP-M1-21.md) | Build the web document store | `FR-COLLAB-004`, `-005`, `-006` (mechanism) | M1-38, M1-16, M1-35 | done |
| [WP-M1-39](work-packages/WP-M1-39.md) | Build the editor frame, the scratch editor and the stories (#166) | `FR-COLLAB-004`, `-005`, `-006` (end to end), `FR-VER-004` (story) | M1-21, M1-31 | done |
| [WP-M1-22](work-packages/WP-M1-22.md) | Add `replace` and `diff` to the document core (#172) | `FR-VER-002`, `-003` (mechanism) | M1-39 | done |
| [WP-M1-40](work-packages/WP-M1-40.md) | Add versions and publication (server, #172) | `FR-VER-001`, `-002`, `-003`, `FR-COLLAB-010` (mechanism) | M1-22 | done |
| [WP-M1-41](work-packages/WP-M1-41.md) | Add restore and discard changes (server, #172) | `FR-VER-002`, `-003`, `FR-COLLAB-010` (mechanism) | M1-40 | done |
| [WP-M1-42](work-packages/WP-M1-42.md) | Build the history panel and the controls of the frame (#172) | `FR-VER-001`, `-002`, `-003` (screens) | M1-41 | done |
| [WP-M1-23](work-packages/WP-M1-23.md) | Build the sandbox launcher and base images (#185) | `NFR-SEC-020`, `-032`, `NFR-REL-002` (launcher, images) | M1-05, M1-08, M1-11; S4 | done |
| [WP-M1-43](work-packages/WP-M1-43.md) | Build sandbox tokens, the sandbox listener and the task kind end to end (#185) | `NFR-SEC-020`, `-021` (tokens, listener, task) | M1-23 | done |
| [WP-M1-44](work-packages/WP-M1-44.md) | Build the sandbox escape suite (#185) | `NFR-SEC-020` (13 checks), `NFR-REL-002` | M1-43 | done |
| [WP-M1-24](work-packages/WP-M1-24.md) | Verify milestone M1 and write its report | US-011 (install part), `NFR-OPS-001` (timed), `NFR-SEC-034`, `-039` (file populated for M1 controls) | M1-23, M1-43, M1-44 and the rest of M1 | done |
| [WP-M1-25](work-packages/WP-M1-25.md) | Write the sheets of milestone M2 | — | M1-24 | done |

## M2 — Connect & Prepare

| ID | Title | Requirements | Depends on | Status |
|---|---|---|---|---|
| [WP-M2-01](work-packages/WP-M2-01.md) | Build the query service: executor, memory budgets, Arrow results, cancellation | `NFR-PERF-013`, `NFR-REL-002` (queries) | M1 | in progress |
| [WP-M2-02](work-packages/WP-M2-02.md) | Build the extract store: Parquet versions, atomic switch, statistics, version retention | `FR-PREP-063`, `-067` | M2-01 | ready |
| [WP-M2-03](work-packages/WP-M2-03.md) | Upload and parse files in the parser sandbox | `FR-PREP-001`…`-003`, `-010`, `NFR-SEC-009` | M2-02 | ready |
| [WP-M2-04](work-packages/WP-M2-04.md) | Add connections and the connector interface (PostgreSQL, MySQL/MariaDB, SQL Server) | `FR-PREP-004`…`-009`, `-011`, `NFR-MNT-007` (connectors) | M2-01 | ready |
| [WP-M2-05](work-packages/WP-M2-05.md) | Build the expression language core: lexer, parser, types, errors | `FR-EXPR-001`…`-003`, `-009` | M1; S3 | ready |
| [WP-M2-06](work-packages/WP-M2-06.md) | Expression functions for the row context, part 1, with the SQL back end | `FR-EXPR-004` (logical, math, type conversion), `-006` | M2-05 | ready |
| [WP-M2-07](work-packages/WP-M2-07.md) | Expression functions for the row context, part 2 | `FR-EXPR-004` (text, date and time) | M2-06 | ready |
| [WP-M2-08](work-packages/WP-M2-08.md) | Build the expression input and the code editor component | `FR-EXPR-010`, `FR-CODE-009` | M2-05 | ready |
| [WP-M2-09](work-packages/WP-M2-09.md) | Build the step framework: definitions, catalogue endpoint, code steps, plan building | `FR-CODE-004`, `-007`, `FR-PREP-047` | M2-01, M2-02; S5 | ready |
| [WP-M2-24](work-packages/WP-M2-24.md) | Generate code from steps and match edited code back to the form | `FR-CODE-001`…`-003`, `-005`, `-006` | M2-09; S5 | ready |
| [WP-M2-10](work-packages/WP-M2-10.md) | Recipe step types: columns and rows | `FR-PREP-040`, `-041` | M2-24, M2-06 | ready |
| [WP-M2-11](work-packages/WP-M2-11.md) | Recipe step types: values, new column, text and dates | `FR-PREP-042`, `-043`, `-046` | M2-24, M2-07 | ready |
| [WP-M2-12](work-packages/WP-M2-12.md) | Recipe step types: combine, reshape, quality rules | `FR-PREP-044`, `-045`, `-048` | M2-24 | ready |
| [WP-M2-13](work-packages/WP-M2-13.md) | Rows and SQL queries: security context, user SQL guard, result cache | `NFR-SEC-007`, `NFR-SEC-004` (queries), `FR-WS-045` (mechanism) | M2-02, M2-07, M2-09 | ready |
| [WP-M2-14](work-packages/WP-M2-14.md) | Recipe document and preview: inputs, sampling, step status | `FR-PREP-020`, `-022`, `-024` | M2-10…-13 | ready |
| [WP-M2-25](work-packages/WP-M2-25.md) | Recipe column profiles, pushdown display and parameters | `FR-PREP-025`, `-027`, `-028` | M2-14 | ready |
| [WP-M2-15](work-packages/WP-M2-15.md) | Build the recipe editor (`SCR-PREP-03`) | `FR-PREP-021`, `-023`, `-026`, `-029` | M2-25, M2-08 | ready |
| [WP-M2-16](work-packages/WP-M2-16.md) | Build the connection dialog and the file import screen (`SCR-PREP-01`, `-02`) | `FR-PREP-002`, `-003`, `-005`, `-007` (screens) | M2-03, M2-04 | ready |
| [WP-M2-17](work-packages/WP-M2-17.md) | Publish datasets: extract or live, column metadata, sensitive columns and masking | `FR-PREP-060`, `-061`, `-068`, `FR-LIN-001` (recording) | M2-14 | ready |
| [WP-M2-18](work-packages/WP-M2-18.md) | Build the job queue and worker; refresh datasets | `FR-PREP-062` (manual, API), `-064`, `-065`, `-066`, `NFR-REL-003` | M2-17 | ready |
| [WP-M2-19](work-packages/WP-M2-19.md) | Build the dataset page and data export (`SCR-PREP-04`) | `FR-PREP-069`, `FR-PREP-064` (screen) | M2-18 | ready |
| [WP-M2-20](work-packages/WP-M2-20.md) | Record lineage and build the lineage graph (`SCR-SHELL-08`) | `FR-LIN-001`…`-003` | M2-17 | ready |
| [WP-M2-21](work-packages/WP-M2-21.md) | Build the core of the `datalab` Python library and export a recipe as a script | `FR-CODE-008` (recipes) | M2-13 | ready |
| [WP-M2-22](work-packages/WP-M2-22.md) | Verify milestone M2 and write its report | US-002, US-010 (refresh part) | all of M2 | ready |
| [WP-M2-23](work-packages/WP-M2-23.md) | Write the sheets of milestone M3 | — | M2-22 | ready |

## M3 — Data Model & Dashboards

| ID | Title | Requirements | Depends on | Status |
|---|---|---|---|---|
| WP-M3-01 | Model document: datasets, relationships, cardinality check, suggestions, ambiguity | `FR-MODEL-001`, `-003`, `-004`, `-005`, `-007` | M2 | listed |
| WP-M3-02 | Semantic planner: joins along relationships and filter propagation | `FR-MODEL-006`, `-008` | M3-01 | listed |
| WP-M3-03 | Aggregate context: aggregation functions, measures, references between measures | `FR-EXPR-004` (aggregation, conditional aggregation), `FR-MODEL-011`, `-012` | M3-02 | listed |
| WP-M3-04 | Filter modification, period functions and the date table | `FR-EXPR-005`, `FR-MODEL-017` | M3-03 | listed |
| WP-M3-05 | Calculated columns; SQL and Python alternatives; same result everywhere | `FR-MODEL-010`, `FR-EXPR-007`, `-008`, `-012` | M3-03 | listed |
| WP-M3-06 | Column properties, semantic types and hierarchies | `FR-MODEL-014`, `-015`, `-016` | M3-01 | listed |
| WP-M3-07 | Rename propagation, guarded deletion, draft and published model | `FR-MODEL-019`, `-020`, `-021` | M3-05 | listed |
| WP-M3-08 | Build the data model editor (`SCR-MODEL-01`) | `FR-MODEL-002` | M3-07 | listed |
| WP-M3-09 | Build the measure editor (`SCR-MODEL-02`) | `FR-MODEL-013` | M3-08 | listed |
| WP-M3-10 | Semantic query endpoint, batches, and use from outside | `FR-MODEL-022` | M3-04 | listed |
| WP-M3-11 | Chart specification and renderer, part 1: bar, line, area, combined, pie, scatter | `FR-DASH-020` (part), `-021`, `-023` | M1 | listed |
| WP-M3-12 | Chart renderer, part 2: remaining types, palettes, text alternative | `FR-DASH-020` (part), `-010`, `-024` | M3-11 | listed |
| WP-M3-13 | Table and matrix visuals | `FR-DASH-020` (table, matrix), `-022` | M3-11 | listed |
| WP-M3-14 | Dashboard document: pages, canvas, layout operations, text and shapes, narrow layout | `FR-DASH-001`, `-002`, `-005`, `-008`, `-011` | M3-10 | listed |
| WP-M3-15 | Build the dashboard editor (`SCR-DASH-01`) | `FR-DASH-003`, `-004`, `-006`, `-007`, `-009`, `-012` | M3-12…-14 | listed |
| WP-M3-16 | Filter controls, scopes, parameters, filter state in the link | `FR-DASH-040`, `-041`, `-047`, `-048` | M3-15 | listed |
| WP-M3-17 | Interactions: cross-filter, drill, drill-through, rows behind a mark, navigation | `FR-DASH-042`…`-045`, `-049` | M3-16 | listed |
| WP-M3-18 | Build the dashboard viewer (`SCR-DASH-02`): publish, share, personal views, presentation | `FR-DASH-046`, `-060`, `-061`, `-062` (hook), `-064`, `-065`, `-066` | M3-17 | listed |
| WP-M3-19 | Export of visuals and pages; usage statistics | `FR-DASH-063`, `-069` | M3-18 | listed |
| WP-M3-20 | Verify milestone M3 and write its report | US-001, US-003 (dashboard part) | all of M3 | listed |
| WP-M3-21 | Write the sheets of milestone M4 | — | M3-20 | listed |

## M4 — Sheets

| ID | Title | Requirements | Depends on | Status |
|---|---|---|---|---|
| WP-M4-01 | Sheet engine core: cells, references, dependency graph, recalculation, error values | `FR-SHEET-020` (engine), `-021`, `-024`, `-025`, `-026` | M2-07; S2 | listed |
| WP-M4-02 | Cell context of the expression language: lookup functions, spill, named ranges | `FR-EXPR-004` (lookup), `FR-SHEET-023`, `-027` | M4-01 | listed |
| WP-M4-03 | Sheet document: tabs and the cell store as a shared document | `FR-SHEET-001`, `-003` | M4-01 | listed |
| WP-M4-04 | Grid component: selection, keyboard, loading of visible rows only | `FR-SHEET-002`, `-004` | M1 | listed |
| WP-M4-05 | Editing: formula bar, clipboard, fill handle, rows and columns, undo, find and replace | `FR-SHEET-005`…`-009`, `-020` (formula bar) | M4-03, M4-04 | listed |
| WP-M4-06 | Number formats and cell styles | `FR-SHEET-040`, `-041` | M4-05 | listed |
| WP-M4-07 | Conditional formatting, data validation, protection | `FR-SHEET-042`, `-044`, `-046` | M4-06 | listed |
| WP-M4-08 | Tables with structured references; precedents and dependents | `FR-SHEET-043`, `-028` | M4-05 | listed |
| WP-M4-09 | Dataset columns and measures in formulas | `FR-SHEET-022` | M4-02, M3 | listed |
| WP-M4-10 | Build the dataset view tab (`SCR-SHEET-02`) | `FR-SHEET-060`, `-061`, `-062`, `-066`, `-067` | M4-04 | listed |
| WP-M4-11 | Build pivot tables (`SCR-SHEET-03`) | `FR-SHEET-063`, `-064`, `-065` | M4-10, M3-13 | listed |
| WP-M4-12 | Charts in a tab | `FR-SHEET-045` | M4-05, M3-12 | listed |
| WP-M4-13 | Import `.xlsx` files with an import report | `FR-SHEET-080`, `-083` | M4-08 | listed |
| WP-M4-14 | Export to `.xlsx`, CSV and PDF; page setup | `FR-SHEET-081`, `-082` | M4-13 | listed |
| WP-M4-15 | Assemble the sheet editor (`SCR-SHEET-01`) and meet the recalculation target | `NFR-PERF-007` (first measurement) | M4-05…-12 | listed |
| WP-M4-16 | Verify milestone M4 and write its report | US-004, US-003 (sheet part) | all of M4 | listed |
| WP-M4-17 | Write the sheets of milestone M5 | — | M4-16 | listed |

## M5 — Notebooks

| ID | Title | Requirements | Depends on | Status |
|---|---|---|---|---|
| WP-M5-01 | Kernel sandbox, kernel agent and the default environment | `FR-NB-040`, `-041` | M1-23 | listed |
| WP-M5-02 | Notebook gateway: kernel channel, shared kernel, restart, idle stop | `FR-COLLAB-007`, `FR-NB-003` (execution), `-047` | M5-01 | listed |
| WP-M5-03 | Data access from the kernel through the `datalab` library; connections and secrets by name | `FR-NB-043`, `-045`, `-046`; checks 7 and 8 of the sandbox hardening checklist (#185) | M5-02, M2-21 | listed |
| WP-M5-04 | Notebook document: cells, operations on cells, stored outputs | `FR-NB-001`, `-002`, `-009` | M1 | listed |
| WP-M5-05 | Build the notebook editor (`SCR-NB-01`): run controls, states, stale cells | `FR-NB-003` (controls), `-004`, `-005` | M5-02, M5-04 | listed |
| WP-M5-06 | Outputs: sandboxed output frame, tables, charts, HTML, errors, dataframe grid | `FR-NB-006`, `-007`, `NFR-SEC-010` (output frame) | M5-05 | listed |
| WP-M5-07 | SQL cells and rich text cells | `FR-NB-008`, `-012` | M5-05 | listed |
| WP-M5-08 | Code assistance, variable panel, resource meter | `FR-NB-010`, `-011`, `-048` | M5-05 | listed |
| WP-M5-09 | Graphical cell framework (`SCR-NB-02`): form, code, both; validation; suggestions | `FR-NB-020`, `-028`, `-029`, `-030` | M5-05, M2-09, M2-24 | listed |
| WP-M5-10 | Python step types: load, save and every recipe transformation | `FR-NB-021`, `-022`, `-027` | M5-09 | listed |
| WP-M5-11 | Python step types: chart, descriptive statistics, statistical tests | `FR-NB-023`, `-024`, `-025` | M5-09, M3-12 | listed |
| WP-M5-12 | Additional environments and network allow-list for kernels | `FR-NB-042`, `-044` | M5-01 | listed |
| WP-M5-13 | Exchange: `.ipynb` import and export; HTML, PDF and script export | `FR-NB-060`, `-061`, `FR-CODE-008` (notebooks) | M5-10 | listed |
| WP-M5-14 | Parameters, published report (`SCR-NB-03`), notebook output as a dashboard visual | `FR-NB-062`, `-064`, `FR-DASH-028` | M5-06 | listed |
| WP-M5-15 | Verify milestone M5 and write its report | US-005, US-003 (notebook part) | all of M5 | listed |
| WP-M5-16 | Write the sheets of milestone M6 | — | M5-15 | listed |

## M6 — Machine Learning

| ID | Title | Requirements | Depends on | Status |
|---|---|---|---|---|
| WP-M6-01 | Experiment tracking store and the logging functions of the library | `FR-ML-060`, `-070`, `-035` | M5 | listed |
| WP-M6-02 | Step types: split, missing values, outliers | `FR-ML-010`, `-011`, `-012` | M5-09 | listed |
| WP-M6-03 | Step types: encoding, scaling, numeric features | `FR-ML-013`, `-014`, `-015` | M6-02 | listed |
| WP-M6-04 | Step types: date, text and aggregated features | `FR-ML-016`, `-017`, `-018` | M6-02 | listed |
| WP-M6-05 | Step types: selection, reduction, imbalance, custom transformer; before/after view | `FR-ML-019`…`-023` | M6-02 | listed |
| WP-M6-06 | Pipeline and saved model format; loading only in a sandbox | `FR-ML-047`, `-082`, `-087` | M6-03 | listed |
| WP-M6-07 | Classical models and hyperparameter search | `FR-ML-030`, `-036` | M6-06, M6-01 | listed |
| WP-M6-08 | Neural network steps: form, architecture diagram, generated PyTorch | `FR-ML-031`…`-034` | M6-06 | listed |
| WP-M6-09 | Training jobs: queue, GPU, live metrics, stop, checkpoints, resume | `FR-ML-040`…`-046`, `FR-NB-049` | M6-08; S4 | listed |
| WP-M6-10 | Evaluation and explanation steps | `FR-ML-064`…`-069` | M6-07 | listed |
| WP-M6-11 | Build the guided experiment screen (`SCR-ML-01`) | `FR-ML-001`, `-002`, `-003`, `FR-NB-026` | M6-10 | listed |
| WP-M6-12 | Build the experiment page, run page and comparison (`SCR-ML-02`…`-04`); re-run | `FR-ML-042` (screen), `-061`, `-062`, `-063` | M6-09 | listed |
| WP-M6-13 | Model registry (`SCR-ML-05`): versions, stages, export, import | `FR-ML-080`, `-081`, `-085`, `-086` | M6-06 | listed |
| WP-M6-14 | Batch prediction (`SCR-ML-06`) | `FR-ML-083` | M6-13 | listed |
| WP-M6-15 | Verify milestone M6 and write its report | US-006, US-007 | all of M6 | listed |
| WP-M6-16 | Write the sheets of milestone M7 | — | M6-15 | listed |

## M7 — Governance

| ID | Title | Requirements | Depends on | Status |
|---|---|---|---|---|
| WP-M7-01 | Capabilities and the permissions tab | `FR-WS-033` | M6 | listed |
| WP-M7-02 | Sharing outside the workspace, access through documents, "who can access" | `FR-WS-034`, `-035`, `-036` | M7-01 | listed |
| WP-M7-03 | Restricted folders and objects; view as another user | `FR-WS-037`, `-038` | M7-02 | listed |
| WP-M7-04 | Row-level security rules: definition, user attributes, propagation, cache | `FR-WS-040`, `-041`, `-043`, `-044`, `-045`, `FR-MODEL-018`, `FR-DASH-062` | M7-01 | listed |
| WP-M7-05 | Row-level security on every access path, with its test matrix | `FR-WS-042` | M7-04 | listed |
| WP-M7-06 | Build the rules screen (`SCR-ADM-02`); datasets derived from secured data | `FR-WS-040` (screen), `-046` | M7-05 | listed |
| WP-M7-07 | Audit: search, export, forwarding, retention, completeness (`SCR-ADM-04`) | `FR-WS-050` (completeness), `-053`, `-054`, `-055` | M6 | listed |
| WP-M7-08 | Schedules and triggers for refreshes, notebooks and predictions | `FR-WS-060`, `-061`, `-066`, `FR-PREP-062` (schedule), `FR-NB-063`, `FR-ML-084` | M6 | listed |
| WP-M7-09 | Build the jobs page (`SCR-ADM-03`); retries | `FR-WS-062`, `-063` | M7-08 | listed |
| WP-M7-10 | Notifications, email and outgoing webhooks | `FR-WS-064`, `-065`, `FR-COLLAB-009` | M7-09 | listed |
| WP-M7-11 | Comments (`SCR-SHELL-07`); viewers see only published states | `FR-COLLAB-008`, `-010` | M7-10 | listed |
| WP-M7-12 | Quotas and usage | `FR-WS-025`, `-026` | M6 | listed |
| WP-M7-13 | Build platform administration (`SCR-ADM-05`); taking administration of a workspace | `FR-WS-080`, `NFR-SEC-041` | M7-12 | listed |
| WP-M7-14 | Document file format and workspace archive: export and import | `FR-VER-005`, `FR-WS-083`, `NFR-MNT-006` | M6 | listed |
| WP-M7-15 | API completeness and published reference; no outside request | `FR-WS-081`, `-082`, `NFR-MNT-005` | M7-13 | listed |
| WP-M7-16 | Personal data of users: export, account deletion, privacy notice | `FR-WS-084`, `-089`, `NFR-SEC-038` | M7-13 | listed |
| WP-M7-17 | Governance of business data and reports (`SCR-ADM-06`) | `FR-WS-085`…`-088`, `NFR-SEC-040` | M7-07, M7-13 | listed |
| WP-M7-18 | Verify milestone M7 and write its report | US-008, US-009, US-010, US-012 | all of M7 | listed |
| WP-M7-19 | Write the sheets of milestone M8 | — | M7-18 | listed |

## M8 — Hardening & release

| ID | Title | Requirements | Depends on | Status |
|---|---|---|---|---|
| WP-M8-01 | Complete the benchmark suite and run it on the reference dataset | `NFR-PERF-015` | M7 | listed |
| WP-M8-02 | Close the gaps against the performance targets | `NFR-PERF-001`…`-014` | M8-01 | listed |
| WP-M8-03 | Backup, restore and continuous archiving | `NFR-REL-004`, `-005` | M7 | listed |
| WP-M8-04 | Upgrade, rollback and crash recovery | `NFR-REL-001`, `-002`, `-003`, `-006` | M8-03 | listed |
| WP-M8-05 | Accessibility and browser audit, with fixes | `NFR-USE-002`, `-003`, `-010` | M7 | listed |
| WP-M8-06 | Sample workspace, guided tours, in-application help; review of messages and confirmations | `NFR-USE-006`…`-009`, `NFR-REL-007` (review) | M7 | listed |
| WP-M8-07 | Complete and review the French translation | `NFR-USE-004` | M8-06 | listed |
| WP-M8-08 | Release pipeline: signed and reproducible artefacts, bill of materials, security policy | `NFR-SEC-030` (bill of materials), `-031`, `-033` | M7 | listed |
| WP-M8-09 | Offline installation archive, ARM64 images, request tracing | `NFR-OPS-002`, `-005`, `-006` | M8-08 | listed |
| WP-M8-10 | Administrator guide and user documentation | `NFR-OPS-008`, `NFR-SEC-037` (guide, health check) | M8-09 | listed |
| WP-M8-11 | Security review: complete the ASVS mapping, review the threat model, fix findings | `NFR-SEC-005`, `-034`, `-039` | M8-08 | listed |
| WP-M8-12 | Usability sessions, final run of every story, release 1.0.0 | `NFR-USE-001`, `NFR-MNT-003`, `NFR-PERF-014` (final) | all of M8 | listed |

## Deviations from the release plan

The release plan assigns requirements to milestones by module. A few requirements move because
they depend on something built later; the plan's goals are unchanged.

| Requirement | Planned | Delivered | Reason |
|---|---|---|---|
| `FR-DASH-028` notebook output as a visual | M3 | M5 (WP-M5-14) | Needs notebooks |
| `FR-MODEL-018`, `FR-DASH-062` row-level security rules | M3 | M7 (WP-M7-04) | Rules are configurable in M7; the hook is in the query path from M2 |
| `FR-NB-063`, `FR-ML-084`, schedule part of `FR-PREP-062` | M5, M6, M2 | M7 (WP-M7-08) | Schedules are built once, in M7 |
| `NFR-SEC-007`, `-009` | M1 | M2 (WP-M2-13, WP-M2-03) | The query service and file parsing start in M2 |
| `privacy.pseudonymise` recipe step type (listed in steps.md) | M2 (step catalogue) | M7, in a work package assigned when its sheets are written | Needs workspace secrets for the salt; no `FR` requirement is assigned to M2 for it |

## Requirements enforced in every work package

From the release plan's "rules that apply from M1": server-side authorisation and an audit event
for every new action, user code only in a sandbox, every document type on the shared-editing
layer, all text in translation files, accessibility and keyboard access per screen, tests citing
identifiers. They are lines of the [definition of done](../06-quality/definition-of-done.md) and
are not repeated per work package.
