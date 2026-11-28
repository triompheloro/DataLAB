# Repository structure

One repository holds all code, documentation and deployment files, so a change that crosses
services is one reviewed commit and development agents see the whole system.

## Layout

```
/
├── CLAUDE.md                    rules for development agents (written in the backlog phase)
├── README.md
├── LICENSE                      AGPL-3.0-or-later
├── docs/                        this specification
├── apps/
│   └── web/                     React application
│       ├── src/shell/           routing, navigation, search
│       ├── src/editors/         recipe, model, sheet, dashboard, notebook, ml, admin
│       ├── src/doc/             document store (Yjs), presence, offline
│       ├── src/data/            data client, Arrow decoding, row windows
│       └── src/i18n/            en.json, fr.json
├── packages/
│   ├── ui/                      design system: tokens, components (no business logic)
│   ├── charts/                  chart specification and ECharts renderer
│   ├── grid/                    data grid and sheet grid (canvas)
│   ├── api-client/              TypeScript client generated from OpenAPI
│   ├── core-wasm/               WebAssembly build of the Rust core (crate/) + TypeScript wrapper
│   └── client-python/           the `datalab` library used inside sandboxes
├── services/
│   ├── api/                     FastAPI application
│   │   └── datalab_api/
│   │       ├── auth/  authz/  audit/
│   │       ├── catalogue/  prepare/  semantic/  documents/
│   │       ├── notebooks/  ml/  jobs/  admin/  sandbox_api/  events/
│   │       └── db/              SQLAlchemy models, Alembic migrations
│   ├── query/                   query service
│   │   └── datalab_query/
│   │       ├── planner/  security/  sqlgen/  guard/
│   │       ├── executor/  extracts/  cache/
│   │       └── connectors/      postgres, mysql, sqlserver, files
│   ├── worker/                  job runner and scheduler
│   ├── launcher/                sandbox launcher
│   └── common/                  shared Python: security context, config, logging, storage interface
├── steps/                       step type definitions (schema, form, generator, matcher, plan builder)
│   ├── sql/                     recipe steps
│   └── python/                  notebook and machine learning steps
├── crates/
│   ├── dl-expr/                 expression language
│   ├── dl-sheet/                spreadsheet engine
│   ├── dl-doc/                  document schemas and file format
│   ├── dl-sync/                 sync service
│   └── dl-py/                   PyO3 bindings exposing dl-expr, dl-sheet, dl-doc to Python (`datalab_core`)
├── images/
│   ├── sandbox-base/            data science base image
│   ├── sandbox-parser/          minimal image for file parsing
│   ├── sandbox-agent/           kernel agent
│   └── keycloak/                identity server: DataLab sign-in theme, realm template
├── deploy/
│   ├── compose/                 docker-compose.yml, datalab.env.example
│   └── cli/                     the `datalab` operator tool
├── tests/
│   ├── e2e/                     Playwright tests, one file per user story (US-001 …)
│   ├── integration/             cross-service tests with real PostgreSQL and DuckDB
│   └── security/                authorisation matrix, row-level security, sandbox escape tests
├── benchmarks/                  data generator and performance suite (NFR-PERF)
└── tools/                       code generation, licence check, lint checks, toolchain set-up,
                                 requirement coverage report
```

## Tooling

| Area | Tool |
|---|---|
| Python | One `uv` workspace for `services/*` and `packages/client-python`; `ruff` for lint and format; `mypy` in strict mode; `pytest` |
| TypeScript | One `pnpm` workspace for `apps/*` and `packages/*`; `eslint`, `prettier`; `tsc` in strict mode; `vitest`; `playwright` |
| Rust | One Cargo workspace for `crates/*`; `rustfmt`, `clippy` with warnings as errors; `cargo test`; `maturin` for the Python extension; `wasm-pack` for WebAssembly |
| Task runner | `just`: `just setup`, `just dev`, `just test`, `just lint`, `just build` work the same for every part |
| Local development | `just dev` starts PostgreSQL and Valkey in containers and all services with reload; sandboxes use the standard runtime locally when gVisor is unavailable, with a visible warning |
| Contracts | OpenAPI is generated from the API service and committed; the TypeScript client is generated from it; a continuous integration check fails if either is stale |

## Module boundaries

These rules are enforced by import-linting in continuous integration.

**Backend**

1. A module of the API service exposes a `service.py` (functions other modules may call) and
   `schemas.py` (their types). Other modules import nothing else from it.
2. Allowed dependency direction:
   `common` ← `auth`, `authz`, `audit` ← `catalogue` ← `prepare` ← `semantic` ←
   `documents`, `notebooks`, `ml` ← `jobs`, `admin`, `sandbox_api`, `events`.
   Modules listed together may import each other (through rule 1). `sandbox_api` serves the
   sandboxes and sits with the last group. `events` serves the server event stream
   ([realtime.md](../05-api/realtime.md#server-events)) and sits with the last group, so that it
   can check any object kind; modules publish events through `datalab_common.events`. `db/` holds the table definitions of every module
   (rule 3): any module may import it, and it imports no other module of the API service.
3. Only `db/` defines tables. A module reads and writes only its own tables; it reaches other
   modules' data through their `service.py`.
4. Every `service.py` function that touches user data takes a `SecurityContext` as first argument.
   There is no way to build one except through `authz`.
5. Only `services/query` imports DuckDB. Only `services/launcher` imports the container runtime
   client: the lint reserves the Python packages `docker` and `podman` (Docker Engine and Podman,
   [ADR-0018](adr/0018-open-source-components-only.md)). Only `services/common` imports the
   PostgreSQL driver `asyncpg`: every query goes through SQLAlchemy, where the SQL lint sees it.

**Frontend**

1. `packages/ui` has no knowledge of DataLab concepts; `apps/web` never defines a colour, size or
   base component.
2. Editors import from `src/doc`, `src/data` and `packages/*`, never from each other. Shared editor
   pieces (editor frame, form/code switch, step list, field list) live in `src/editors/shared`.
3. Network access only through `packages/api-client`, `src/doc` and `src/data`.
4. All user-visible strings come from `src/i18n`.

**Rust**

1. `dl-expr` depends on no other DataLab crate. `dl-sheet` and `dl-doc` may depend on `dl-expr`.
   `dl-sync` depends on `dl-doc`.
2. `dl-expr`, `dl-sheet` and `dl-doc` compile to both native and `wasm32` targets; no file system
   or network access in them.
3. `unsafe` is forbidden in all crates except the binding layers, which require it: `dl-py` and
   the WebAssembly crate `dl-wasm` (`packages/core-wasm/crate`, whose own code denies it).
4. The two bindings expose the same functions from one source file, `crates/dl-py/src/shared.rs`,
   which the WebAssembly crate includes; a cross-target test checks that native Rust, Python and
   WebAssembly give byte-identical results (#155).

## Where a feature lives

Adding a graphical step type touches exactly one directory in `steps/`, plus its translations and
tests. Adding a connector touches one directory in `services/query/datalab_query/connectors/`.
Adding a chart type touches `packages/charts`. These are the extension points of `NFR-MNT-007`.
