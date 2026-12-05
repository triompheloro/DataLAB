# Traceability matrix

Every requirement of release R1, linked to the screen where the user meets it, the component that
implements it and the work package that delivers it. No R1 requirement is without a work package.

## How to read it

- **Requirement** — identifiers from [01-requirements](../01-requirements/README.md). A range
  `-001…-004` includes both ends and only R1 requirements.
- **Screen** — identifiers from [03-ux](../03-ux/README.md). "Frame" is the editor frame and
  "Shell" the application shell of
  [information-architecture.md](../03-ux/information-architecture.md). "—" means the requirement
  has no screen of its own.
- **Component** — paths of [repository.md](../02-architecture/repository.md). `api/<module>` is
  `services/api/datalab_api/<module>`; `query/<module>` is `services/query/datalab_query/<module>`;
  `web/<folder>` is `apps/web/src/<folder>`.
- **Work package** — identifiers of [backlog.md](backlog.md), without the `WP-` prefix. When
  several are listed, the first delivers the mechanism and the others complete it.

Counts: 425 requirements are defined; 30 belong to R2 (listed at the end); 395 belong to R1 and
appear below.

## Maintenance

- A work package that delivers a requirement not listed for it here, or fails to deliver one that
  is, corrects this file in the same pull request.
- The work package that writes the sheets of a milestone (WP-M1-25 and its equivalents) checks
  the rows of that milestone against the new sheets.
- The specification check of continuous integration verifies that every R1 identifier of
  `docs/01-requirements` appears in this file and that every work package named here exists in
  the backlog.

## Platform — code generation (`FR-CODE`)

| Requirement | Screen | Component | Work package |
|---|---|---|---|
| `FR-CODE-001`…`-003` | `SCR-PREP-03`, `SCR-NB-02` | `steps/`, `api/prepare` | M2-24; S5 |
| `FR-CODE-004` | `SCR-PREP-03`, `SCR-NB-02` | `steps/`, `api/prepare` | M2-09; S5 |
| `FR-CODE-005`, `-006` | `SCR-PREP-03`, `SCR-NB-02` (form/code switch) | `steps/` (matcher), `web/editors/shared` | M2-24; S5 |
| `FR-CODE-007` | `SCR-PREP-03`, `SCR-NB-01` | `steps/` | M2-09 |
| `FR-CODE-008` | `SCR-PREP-03`, `SCR-NB-01` (export menu) | `packages/client-python`, `api/prepare`, `api/notebooks` | M2-21, M5-13 |
| `FR-CODE-009` | Code editor component | `packages/ui`, `web/editors/shared` | M2-08 |

## Platform — expression language (`FR-EXPR`)

| Requirement | Screen | Component | Work package |
|---|---|---|---|
| `FR-EXPR-001`…`-003`, `-009` | Expression input | `crates/dl-expr` | M2-05; S3 |
| `FR-EXPR-004` | Expression input | `crates/dl-expr` | M2-06, M2-07, M3-03, M4-02 |
| `FR-EXPR-005` | `SCR-MODEL-02` | `crates/dl-expr`, `query/planner` | M3-04; S3 |
| `FR-EXPR-006` | — | `crates/dl-expr`, `query/sqlgen` | M2-06; S3 |
| `FR-EXPR-007`, `-008`, `-012` | `SCR-MODEL-02` | `crates/dl-expr`, `query/planner`, `services/launcher` | M3-05 |
| `FR-EXPR-010` | Expression input | `packages/ui`, `packages/core-wasm` | M2-08 |

## Platform — shared editing (`FR-COLLAB`)

| Requirement | Screen | Component | Work package |
|---|---|---|---|
| `FR-COLLAB-001`, `-002` | Frame | `crates/dl-sync`, `api/documents` | M1-20 |
| `FR-COLLAB-003` | — | `crates/dl-doc` | M1-19; S2 |
| `FR-COLLAB-004` | Frame (presence) | `crates/dl-sync`, `web/doc`, `web/editors/shared` | M1-20, M1-21 (mechanism), M1-39 (end to end) |
| `FR-COLLAB-005`, `-006` | Frame (undo, connection state) | `web/doc`, `web/editors/shared` | M1-21 (mechanism), M1-39 (end to end) |
| `FR-COLLAB-007` | `SCR-NB-01` | `api/notebooks`, `images/sandbox-agent` | M5-02 |
| `FR-COLLAB-008` | `SCR-SHELL-07` | `api/documents`, `web/editors/shared` | M7-11 |
| `FR-COLLAB-009` | Shell (notifications) | `api/jobs`, `web/shell` | M7-10 |
| `FR-COLLAB-010` | Frame (publish), viewers | `api/documents` | M1-40, M1-41, M7-11 |

## Platform — versions (`FR-VER`)

| Requirement | Screen | Component | Work package |
|---|---|---|---|
| `FR-VER-001`…`-003` | `SCR-SHELL-06`, Frame | `api/documents`, `crates/dl-doc` | M1-22 (core `replace`, `diff`), M1-40 (versions, publication), M1-41 (restore, discard), M1-42 (screen) |
| `FR-VER-004` | `SCR-ADM-01` (recycle bin tab) | `api/catalogue` | M1-13, M1-31, M1-39 |
| `FR-VER-005` | Object menu (export, import) | `crates/dl-doc`, `api/documents` | M7-14 |

## Platform — lineage (`FR-LIN`)

| Requirement | Screen | Component | Work package |
|---|---|---|---|
| `FR-LIN-001`…`-003` | `SCR-SHELL-08`, `SCR-PREP-04` | `api/catalogue` | M2-20 (graph, documents), M2-17 (recording for recipes) |

## Platform — navigation (`FR-NAV`)

| Requirement | Screen | Component | Work package |
|---|---|---|---|
| `FR-NAV-001` | `SCR-SHELL-02` | `api/catalogue`, `web/shell` | M1-13, M1-29 |
| `FR-NAV-002`, `-004`, `-005` | `SCR-SHELL-03` | `api/catalogue`, `web/shell` | M1-13, M1-17 |
| `FR-NAV-003` | `SCR-SHELL-04` | `api/catalogue`, `web/shell` | M1-13, M1-29, M2-17 (column names) |
| `FR-NAV-006` | `SCR-SHELL-09` | `web/i18n`, `web/shell` | M1-16, M1-30 |
| `FR-NAV-007` | `SCR-SHELL-09` | `packages/ui` | M1-15, M1-16, M1-30 |
| `FR-NAV-008` | Every screen; shortcut help panel | `packages/ui`, `web/shell` | M1-15, M1-16, then each screen |

## Connect & Prepare (`FR-PREP`)

| Requirement | Screen | Component | Work package |
|---|---|---|---|
| `FR-PREP-001`…`-003`, `-010` | `SCR-PREP-02` | `api/prepare`, `images/sandbox-parser`, `query/connectors` | M2-03, M2-16 |
| `FR-PREP-004`…`-009`, `-011` | `SCR-PREP-01` | `api/prepare`, `query/connectors` | M2-04, M2-16 |
| `FR-PREP-020`, `-022`, `-024` | `SCR-PREP-03` | `api/prepare`, `query/planner` | M2-14 |
| `FR-PREP-025`, `-027`, `-028` | `SCR-PREP-03` | `api/prepare`, `query/planner` | M2-25 |
| `FR-PREP-021`, `-023`, `-026`, `-029` | `SCR-PREP-03` | `web/editors` (recipe) | M2-15 |
| `FR-PREP-040`, `-041` | `SCR-PREP-03` (step forms) | `steps/sql` | M2-10 (with M2-24) |
| `FR-PREP-042`, `-043`, `-046` | `SCR-PREP-03` (step forms) | `steps/sql` | M2-11 |
| `FR-PREP-044`, `-045`, `-048` | `SCR-PREP-03` (step forms) | `steps/sql` | M2-12 |
| `FR-PREP-047` | `SCR-PREP-03` (code step) | `steps/`, `query/guard` | M2-09 |
| `FR-PREP-060`, `-061`, `-068` | `SCR-PREP-03` (publish), `SCR-PREP-04` | `api/prepare`, `query/extracts` | M2-17 |
| `FR-PREP-062` | `SCR-PREP-04`, `SCR-ADM-03` | `services/worker`, `api/jobs` | M2-18 (manual, API), M7-08 (schedule) |
| `FR-PREP-063`, `-067` | `SCR-PREP-04` | `query/extracts` | M2-02 |
| `FR-PREP-064`…`-066` | `SCR-PREP-04` | `services/worker`, `api/jobs`, `query/extracts` | M2-18, M2-19 |
| `FR-PREP-069` | `SCR-PREP-04` | `api/prepare`, `query/executor` | M2-19 |

## Data Model (`FR-MODEL`)

| Requirement | Screen | Component | Work package |
|---|---|---|---|
| `FR-MODEL-001`, `-003`, `-004`, `-005`, `-007` | `SCR-MODEL-01` | `api/semantic`, `crates/dl-doc` | M3-01 |
| `FR-MODEL-002` | `SCR-MODEL-01` | `web/editors` (model) | M3-08 |
| `FR-MODEL-006`, `-008` | — | `query/planner` | M3-02 |
| `FR-MODEL-010` | `SCR-MODEL-01` | `api/semantic`, `crates/dl-expr` | M3-05 |
| `FR-MODEL-011`, `-012` | `SCR-MODEL-02` | `crates/dl-expr`, `query/planner` | M3-03 |
| `FR-MODEL-013` | `SCR-MODEL-02` | `web/editors` (model) | M3-09 |
| `FR-MODEL-014`…`-016` | `SCR-MODEL-01` (column properties) | `api/semantic` | M3-06 |
| `FR-MODEL-017` | `SCR-MODEL-01` | `api/semantic`, `crates/dl-expr` | M3-04 |
| `FR-MODEL-018` | `SCR-ADM-02` | `query/security` | M7-04 |
| `FR-MODEL-019`…`-021` | `SCR-MODEL-01`, Frame | `api/semantic`, `api/documents` | M3-07 |
| `FR-MODEL-022` | — | `api/semantic`, `query/planner`, `packages/client-python` | M3-10 |

## Sheets (`FR-SHEET`)

| Requirement | Screen | Component | Work package |
|---|---|---|---|
| `FR-SHEET-001`, `-003` | `SCR-SHEET-01` | `crates/dl-doc`, `crates/dl-sheet` | M4-03; S2 |
| `FR-SHEET-002`, `-004` | `SCR-SHEET-01` | `packages/grid` | M4-04 |
| `FR-SHEET-005`…`-009` | `SCR-SHEET-01` | `web/editors` (sheet), `packages/grid` | M4-05 |
| `FR-SHEET-020` | `SCR-SHEET-01` (formula bar) | `crates/dl-sheet`, `web/editors` (sheet) | M4-01, M4-05 |
| `FR-SHEET-021`, `-024`…`-026` | `SCR-SHEET-01` | `crates/dl-sheet` | M4-01 |
| `FR-SHEET-022` | `SCR-SHEET-01` | `crates/dl-sheet`, `query/planner` | M4-09 |
| `FR-SHEET-023`, `-027` | `SCR-SHEET-01` | `crates/dl-sheet`, `crates/dl-expr` | M4-02 |
| `FR-SHEET-028`, `-043` | `SCR-SHEET-01` | `crates/dl-sheet`, `web/editors` (sheet) | M4-08 |
| `FR-SHEET-040`, `-041` | `SCR-SHEET-01` | `crates/dl-sheet`, `packages/grid` | M4-06 |
| `FR-SHEET-042`, `-044`, `-046` | `SCR-SHEET-01` | `crates/dl-sheet`, `web/editors` (sheet) | M4-07 |
| `FR-SHEET-045` | `SCR-SHEET-01` | `packages/charts` | M4-12 |
| `FR-SHEET-060`…`-062`, `-066`, `-067` | `SCR-SHEET-02` | `packages/grid`, `web/data`, `query/executor` | M4-10 |
| `FR-SHEET-063`…`-065` | `SCR-SHEET-03` | `web/editors` (sheet), `query/planner` | M4-11 |
| `FR-SHEET-080`, `-083` | `SCR-SHEET-01` (import report) | `crates/dl-sheet`, `images/sandbox-parser` | M4-13 |
| `FR-SHEET-081`, `-082` | `SCR-SHEET-01` (export, page setup) | `crates/dl-sheet`, `services/worker` | M4-14 |

## Dashboards (`FR-DASH`)

| Requirement | Screen | Component | Work package |
|---|---|---|---|
| `FR-DASH-001`, `-002`, `-005`, `-008`, `-011` | `SCR-DASH-01` | `crates/dl-doc`, `web/editors` (dashboard) | M3-14 |
| `FR-DASH-003`, `-004`, `-006`, `-007`, `-009`, `-012` | `SCR-DASH-01` | `web/editors` (dashboard) | M3-15 |
| `FR-DASH-010`, `-024` | `SCR-DASH-01`, `-02` | `packages/charts` | M3-12 |
| `FR-DASH-020` | `SCR-DASH-01` | `packages/charts`, `packages/grid` | M3-11, M3-12, M3-13 |
| `FR-DASH-021`, `-023` | `SCR-DASH-01` | `packages/charts` | M3-11 |
| `FR-DASH-022` | `SCR-DASH-01` | `packages/charts`, `packages/grid` | M3-13 |
| `FR-DASH-028` | `SCR-DASH-01`, `SCR-NB-01` | `api/notebooks`, `web/editors` (dashboard) | M5-14 |
| `FR-DASH-040`, `-041`, `-047`, `-048` | `SCR-DASH-01`, `-02` | `web/editors` (dashboard), `api/semantic` | M3-16 |
| `FR-DASH-042`…`-045`, `-049` | `SCR-DASH-01`, `-02` | `web/editors` (dashboard), `query/planner` | M3-17 |
| `FR-DASH-046`, `-060`, `-061`, `-064`…`-066` | `SCR-DASH-02`, `SCR-SHELL-05` | `web/editors` (dashboard), `api/documents` | M3-18 |
| `FR-DASH-062` | `SCR-DASH-02`, `SCR-ADM-02` | `query/security` | M3-18 (hook), M7-04 |
| `FR-DASH-063`, `-069` | `SCR-DASH-02` | `services/worker`, `api/documents` | M3-19 |

## Notebooks (`FR-NB`)

| Requirement | Screen | Component | Work package |
|---|---|---|---|
| `FR-NB-001`, `-002`, `-009` | `SCR-NB-01` | `crates/dl-doc`, `api/notebooks` | M5-04 |
| `FR-NB-003` | `SCR-NB-01` | `api/notebooks`, `web/editors` (notebook) | M5-02, M5-05 |
| `FR-NB-004`, `-005` | `SCR-NB-01` | `web/editors` (notebook) | M5-05 |
| `FR-NB-006`, `-007` | `SCR-NB-01` (outputs) | `web/editors` (notebook), `packages/grid` | M5-06 |
| `FR-NB-008`, `-012` | `SCR-NB-01` | `api/notebooks`, `query/guard` | M5-07 |
| `FR-NB-010`, `-011`, `-048` | `SCR-NB-01` | `images/sandbox-agent`, `web/editors` (notebook) | M5-08 |
| `FR-NB-020`, `-028`…`-030` | `SCR-NB-02` | `steps/python`, `web/editors/shared` | M5-09 |
| `FR-NB-021`, `-022`, `-027` | `SCR-NB-02` | `steps/python` | M5-10 |
| `FR-NB-023`…`-025` | `SCR-NB-02` | `steps/python`, `packages/charts` | M5-11 |
| `FR-NB-026` | `SCR-NB-02`, `SCR-ML-01` | `steps/python` | M6-11 |
| `FR-NB-040`, `-041` | `SCR-NB-01` | `images/sandbox-base`, `images/sandbox-agent`, `services/launcher` | M5-01 |
| `FR-NB-042`, `-044` | `SCR-ADM-05` (environments, network) | `services/launcher`, `api/admin` | M5-12 |
| `FR-NB-043`, `-045` | `SCR-NB-01` | `api/sandbox_api`, `packages/client-python` | M5-03 (with checks 7 and 8 of the sandbox hardening checklist) |
| `FR-NB-046` | `SCR-ADM-01` (secrets), `SCR-NB-01` | `api/admin`, `api/sandbox_api` | M1-12 (storage), M5-03 (use) |
| `FR-NB-047` | `SCR-NB-01` | `api/notebooks` | M5-02 |
| `FR-NB-049` | `SCR-NB-01` | `services/launcher`, `services/worker` | M6-09 |
| `FR-NB-060`, `-061` | `SCR-NB-01` (import, export) | `api/notebooks`, `crates/dl-doc` | M5-13 |
| `FR-NB-062`, `-064` | `SCR-NB-03` | `api/notebooks`, `services/worker` | M5-14 |
| `FR-NB-063` | `SCR-ADM-03` | `services/worker`, `api/jobs` | M7-08 |

## Machine Learning (`FR-ML`)

| Requirement | Screen | Component | Work package |
|---|---|---|---|
| `FR-ML-001`…`-003` | `SCR-ML-01` | `web/editors` (ml), `api/ml` | M6-11 |
| `FR-ML-010`…`-012` | `SCR-NB-02`, `SCR-ML-01` | `steps/python` | M6-02 |
| `FR-ML-013`…`-015` | `SCR-NB-02`, `SCR-ML-01` | `steps/python` | M6-03 |
| `FR-ML-016`…`-018` | `SCR-NB-02`, `SCR-ML-01` | `steps/python` | M6-04 |
| `FR-ML-019`…`-023` | `SCR-NB-02`, `SCR-ML-01` | `steps/python` | M6-05 |
| `FR-ML-030`, `-036` | `SCR-NB-02`, `SCR-ML-01` | `steps/python`, `packages/client-python` | M6-07 |
| `FR-ML-031`…`-034` | `SCR-NB-02`, `SCR-ML-01` | `steps/python` | M6-08 |
| `FR-ML-035`, `-060`, `-070` | `SCR-ML-02`, `-03` | `api/ml`, `packages/client-python` | M6-01 |
| `FR-ML-040`…`-046` | `SCR-ML-03`, `SCR-ADM-03` | `services/worker`, `services/launcher`, `api/ml` | M6-09, M6-12 (`-042` screen); S4 |
| `FR-ML-047`, `-082`, `-087` | — | `api/ml`, `packages/client-python`, `services/launcher` | M6-06 |
| `FR-ML-061`…`-063` | `SCR-ML-02`, `-03`, `-04` | `web/editors` (ml), `api/ml` | M6-12 |
| `FR-ML-064`…`-069` | `SCR-NB-02`, `SCR-ML-03` | `steps/python` | M6-10 |
| `FR-ML-080`, `-081`, `-085`, `-086` | `SCR-ML-05` | `api/ml` | M6-13 |
| `FR-ML-083` | `SCR-ML-06` | `api/ml`, `services/worker` | M6-14 |
| `FR-ML-084` | `SCR-ADM-03` | `services/worker`, `api/jobs` | M7-08 |

## Workspace & Administration (`FR-WS`)

| Requirement | Screen | Component | Work package |
|---|---|---|---|
| `FR-WS-001` | `SCR-SHELL-01` | `images/keycloak`, `api/auth` | M1-06, M1-07 |
| `FR-WS-002`…`-004`, `-008` | `SCR-SHELL-01` | `images/keycloak` | M1-06 |
| `FR-WS-005` | `SCR-SHELL-09` (sessions) | `api/auth` | M1-07, M1-30 |
| `FR-WS-006` | — | `api/auth` | M1-07 |
| `FR-WS-007` | `SCR-SHELL-09` (API tokens) | `api/auth` | M1-08, M1-30 |
| `FR-WS-020`, `-021` | `SCR-ADM-05` (users, groups) | `api/admin`, `api/auth` | M1-12, M1-08 (tokens end), M1-33, M1-34, M1-36 |
| `FR-WS-022` | `SCR-SHELL-03`, `SCR-ADM-05` | `api/catalogue`, `api/admin` | M1-12, M1-31, M1-32, M1-36 |
| `FR-WS-023` | `SCR-ADM-01` | `api/catalogue` | M1-12, M1-18 |
| `FR-WS-024` | `SCR-SHELL-03` | `api/catalogue`, `api/auth` | M1-07 (creation), M1-12 |
| `FR-WS-025`, `-026` | `SCR-ADM-01` (quotas), `SCR-ADM-05` | `api/admin`, `services/launcher`, `query/executor` | M7-12 |
| `FR-WS-030`, `-031` | — | `api/authz` | M1-11 |
| `FR-WS-032` | `SCR-SHELL-05` | `api/authz`, `api/catalogue` | M1-11, M1-13, M1-18 |
| `FR-WS-033` | `SCR-ADM-01` (permissions) | `api/authz` | M7-01 |
| `FR-WS-034`…`-036` | `SCR-SHELL-05` | `api/authz`, `api/catalogue` | M7-02 |
| `FR-WS-037`, `-038` | `SCR-ADM-01` (view as), `SCR-SHELL-05` | `api/authz` | M7-03 |
| `FR-WS-040`, `-041`, `-043`, `-044` | `SCR-ADM-02` | `query/security`, `api/semantic` | M7-04, M7-06 (`-040` screen) |
| `FR-WS-042` | — | `query/security`, `api/sandbox_api` | M7-05 |
| `FR-WS-045` | — | `query/cache` | M2-13 (mechanism), M7-04 |
| `FR-WS-046` | `SCR-ADM-02`, `SCR-PREP-04` | `api/prepare`, `query/security` | M7-06 |
| `FR-WS-050` | — | `api/audit` | M1-10 (mechanism), each feature, M7-07 (completeness) |
| `FR-WS-051`, `-052` | — | `api/audit` | M1-10 |
| `FR-WS-053`…`-055` | `SCR-ADM-04` | `api/audit`, `services/worker` | M7-07 |
| `FR-WS-060`, `-061`, `-066` | `SCR-ADM-03`, schedule dialog | `services/worker`, `api/jobs` | M7-08 |
| `FR-WS-062`, `-063` | `SCR-ADM-03` | `api/jobs`, `services/worker` | M7-09 |
| `FR-WS-064`, `-065` | Shell (notifications), `SCR-SHELL-09` | `api/jobs`, `services/worker` | M7-10 |
| `FR-WS-080` | `SCR-ADM-05` | `api/admin`, `web/editors` (admin) | M7-13 |
| `FR-WS-081` | — | `services/api`, `packages/api-client` | M7-15 |
| `FR-WS-082` | Every screen | `deploy/compose` (gateway), `apps/web` | M1-14 (no outside resource), M7-15 |
| `FR-WS-083` | `SCR-ADM-01` (export, import) | `api/admin`, `crates/dl-doc`, `services/worker` | M7-14 |
| `FR-WS-084`, `-089` | `SCR-SHELL-09`, `SCR-SHELL-01`, `SCR-ADM-05` (privacy notice) | `api/admin`, `api/auth` | M7-16 |
| `FR-WS-085`, `-087`, `-088` | `SCR-PREP-04` (privacy and retention) | `api/prepare`, `query/extracts`, `services/worker` | M7-17 |
| `FR-WS-086` | `SCR-ADM-06` | `api/admin` | M7-17 |

## Performance (`NFR-PERF`)

Each target is first measured by the work package that builds the feature, then closed in M8.

| Requirement | Screen | Component | Work package |
|---|---|---|---|
| `NFR-PERF-001`, `-002`, `-011` | Shell, every editor | `apps/web` | M8-02 |
| `NFR-PERF-003`, `-004` | `SCR-DASH-02` | `services/query` | S1, M8-02 |
| `NFR-PERF-005`, `-009` | `SCR-PREP-03`, `-04` | `services/query`, `services/worker` | M8-02 |
| `NFR-PERF-006`, `-008` | `SCR-SHEET-02` | `packages/grid`, `web/data`, `services/query` | M8-02 |
| `NFR-PERF-007` | `SCR-SHEET-01` | `crates/dl-sheet` | M4-15 (first measurement), M8-02 |
| `NFR-PERF-010` | `SCR-NB-01` | `services/launcher` | M8-02 |
| `NFR-PERF-012` | Frame | `crates/dl-sync` | S2, M1-20, M8-02 |
| `NFR-PERF-013` | — | `query/executor` | S1, M2-01, M8-02 |
| `NFR-PERF-014` | — | Whole deployment | M8-02, M8-12 (final run) |
| `NFR-PERF-015` | — | `benchmarks/` | M8-01 |

## Security (`NFR-SEC`)

| Requirement | Screen | Component | Work package |
|---|---|---|---|
| `NFR-SEC-001` | — | `deploy/compose` (gateway, internal TLS) | M1-05 |
| `NFR-SEC-002` | — | `services/common` (cryptography), `deploy/cli` | M1-09 |
| `NFR-SEC-003` | — | `images/keycloak`, `api/auth` | M1-06 (passwords), M1-08 (tokens) |
| `NFR-SEC-004` | — | `api/authz`, `query/security` | M1-11 (requests), M2-13 (queries), M7-05 |
| `NFR-SEC-005` | — | Whole application | M8-11 |
| `NFR-SEC-006` | Every screen | `deploy/compose` (gateway), `apps/web` | M1-14 |
| `NFR-SEC-007` | — | `query/guard` | M2-13 |
| `NFR-SEC-008` | — | `services/common`, `api/db` | M1-04 (parameterised queries), M1-14 (validation) |
| `NFR-SEC-009` | `SCR-PREP-02` | `images/sandbox-parser`, `services/launcher` | M2-03 |
| `NFR-SEC-010` | `SCR-NB-01` (outputs), rich text | `services/common` (sanitiser), `apps/web` | M1-14 (sanitiser), M5-06 (output frame) |
| `NFR-SEC-020`, `-021` | — | `services/launcher`, `images/sandbox-*`, `api/sandbox_api` | M1-23 (launcher, images), M1-43 (tokens, listener, task), M1-44 (escape suite); S4 |
| `NFR-SEC-022` | `SCR-ADM-05` (network) | `services/common` (outgoing guard) | M1-14 |
| `NFR-SEC-030` | — | `.github/`, `tools/` | M1-02 (pin, scan), M8-08 (bill of materials) |
| `NFR-SEC-031`, `-033` | — | `.github/` (release), root `SECURITY.md` | M8-08 |
| `NFR-SEC-032` | — | `images/` | M1-05, M1-23 (sandbox images), then each image |
| `NFR-SEC-034` | — | `docs/04-security/threat-model.md` | M1-24, each milestone report, M8-11 |
| `NFR-SEC-035`, `-036` | — | `deploy/` | M1-05 |
| `NFR-SEC-037` | `SCR-ADM-05` (health) | `deploy/cli` (doctor), administrator guide | M8-10 |
| `NFR-SEC-038` | `SCR-SHELL-09`, `SCR-ADM-05` | `api/admin`, `docs/04-security/privacy.md` | M7-16 |
| `NFR-SEC-039` | — | `docs/04-security/asvs.yaml`, `tools/` | M1-24, M8-11 |
| `NFR-SEC-040` | `SCR-ADM-06` | `api/admin`, `api/audit` | M7-17 |
| `NFR-SEC-041` | `SCR-ADM-05` (taking administration) | `api/authz`, `api/admin` | M1-11 (no implicit access), M7-13 |

## Reliability (`NFR-REL`)

| Requirement | Screen | Component | Work package |
|---|---|---|---|
| `NFR-REL-001` | Frame (save state) | `crates/dl-sync` | M1-20, M8-04 |
| `NFR-REL-002` | — | `services/launcher`, `query/executor` | M1-23 (sandboxes), M1-44 (escape suite), M2-01 (queries), M8-04 |
| `NFR-REL-003` | `SCR-ADM-03` | `services/worker`, `deploy/compose` | M2-18, M8-04 |
| `NFR-REL-004`, `-005` | — | `deploy/cli` (backup, restore) | M8-03 |
| `NFR-REL-006` | — | `deploy/cli` (upgrade), `api/db` | M8-04 |
| `NFR-REL-007` | Every screen (error states) | `services/common`, `web/shell` | M1-03, M1-16, M8-06 (review) |

## Usability (`NFR-USE`)

| Requirement | Screen | Component | Work package |
|---|---|---|---|
| `NFR-USE-001` | US-001 screens | Whole application | M8-12 |
| `NFR-USE-002` | Every screen | `packages/ui`, every screen | M1-15, each screen, M8-05 |
| `NFR-USE-003`, `-010` | Every screen | `apps/web` | M8-05 |
| `NFR-USE-004` | Every screen | `web/i18n` | M1-16, each screen, M8-07 |
| `NFR-USE-005` | Every screen | `packages/ui` | M1-15 |
| `NFR-USE-006` | Every screen | `packages/ui`, `apps/web` | Each screen, M8-06 (review) |
| `NFR-USE-007` | Every screen | `web/shell`, `packages/ui` | M1-16, M8-06 (review) |
| `NFR-USE-008`, `-009` | `SCR-SHELL-02`, help panel | `apps/web`, sample workspace | M8-06 |

## Operations (`NFR-OPS`)

| Requirement | Screen | Component | Work package |
|---|---|---|---|
| `NFR-OPS-001` | — | `deploy/` | M1-05, M1-24 (timed) |
| `NFR-OPS-002`, `-006` | — | `deploy/`, `images/` | M8-09 |
| `NFR-OPS-003`, `-004` | `SCR-ADM-05` (health) | `services/common` | M1-03 |
| `NFR-OPS-005` | — | `services/common` | M1-03 (correlation identifier), M8-09 (traces) |
| `NFR-OPS-008` | — | Administrator guide | M8-10 |

## Maintainability (`NFR-MNT`)

| Requirement | Screen | Component | Work package |
|---|---|---|---|
| `NFR-MNT-001` | — | Root licence files, `tools/` (licence check) | M1-01, M1-02 |
| `NFR-MNT-002` | — | `.github/`, `tools/` | M1-02 |
| `NFR-MNT-003` | — | `tests/e2e` | Each milestone verification, M8-12 |
| `NFR-MNT-004` | — | Tool configuration, `.github/` | M1-01, M1-02 |
| `NFR-MNT-005` | — | `services/api`, `packages/api-client` | M7-15 |
| `NFR-MNT-006` | — | `crates/dl-doc` | M1-19 (versioning mechanism), M7-14 |
| `NFR-MNT-007` | — | `query/connectors` | M2-04 |
| `NFR-MNT-008` | — | `docs/02-architecture/adr`, `tools/` (specification check) | M1-02, then every change of decision |

## User stories

| Story | End-to-end test delivered by |
|---|---|
| US-001 | M3-20 |
| US-002 | M2-22 |
| US-003 | M3-20, M4-16, M5-15 (one part each) |
| US-004 | M4-16 |
| US-005 | M5-15 |
| US-006, US-007 | M6-15 |
| US-008, US-012 | M7-18 |
| US-009 | M1-21 and M1-39 (shared editing part), M7-18 |
| US-010 | M2-22 (refresh part), M7-18 |
| US-011 | M1-24 (installation part), M8-12 |

## Requirements outside R1

Not in the backlog. They are listed so that the design leaves room for them.

`FR-CODE-010`, `FR-EXPR-011`, `FR-VER-006`, `FR-LIN-004`, `FR-PREP-012`, `-030`, `-049`, `-070`,
`FR-MODEL-009`, `-023`, `FR-SHEET-068`, `FR-DASH-025`, `-026`, `-027`, `-067`, `-068`,
`FR-NB-013`, `-031`, `-065`, `FR-ML-024`, `-037`, `-038`, `-048`, `-088`…`-091`, `FR-WS-009`,
`NFR-REL-008`, `NFR-OPS-007`.
