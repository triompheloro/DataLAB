# Architecture

How DataLab is built to meet the [requirements](../01-requirements/README.md). Every significant
choice is justified in a decision record under [`adr/`](adr/).

## Documents

| Document | Content |
|---|---|
| [c4.md](c4.md) | System context, containers and components (C4 model) |
| [data-model.md](data-model.md) | Metadata database schema and file storage layout |
| [query-engine.md](query-engine.md) | Extracts, query path, expression compiler, step code generation, caching |
| [collaboration.md](collaboration.md) | Simultaneous editing, document storage, versions, publishing |
| [sandbox.md](sandbox.md) | Execution of user code: kernels, training jobs, GPU, experiment tracking |
| [runtime-flows.md](runtime-flows.md) | Sequence diagrams of the main flows |
| [deployment.md](deployment.md) | Docker Compose topology, networks, volumes, configuration, backup |
| [repository.md](repository.md) | Monorepo layout, tooling, module boundaries |
| [adr/](adr/) | Architecture decision records |

## Architecture in one page

DataLab is a web application made of a small number of services, deployed together with Docker
Compose on one server.

- The **browser application** (React, TypeScript) holds the editors. Documents are shared
  data structures synchronised in real time; heavy data never enters the browser, only the rows
  and aggregates being displayed.
- The **API service** (Python) is the only entry point for commands: it authenticates, authorises,
  stores metadata in PostgreSQL and writes the audit log.
- The **sync service** (Rust) carries simultaneous editing over WebSocket.
- The **query service** (Python with DuckDB) answers every data question. It reads extracts stored
  as Parquet files, injects row-level security, and is the only component that touches data files.
- The **worker** runs background jobs: refreshes, schedules, exports, batch predictions.
- The **launcher** starts **sandboxes**: isolated containers where all user code runs (notebook
  kernels, training jobs, Python steps and expressions, file parsing, model loading).
- A **Rust core library** implements the expression language and the spreadsheet calculation
  engine once, and is used from the browser (WebAssembly), the Python services (native extension)
  and the sync service.

## Technology choices

Exact versions are the current stable releases when implementation starts, pinned in lock files.
Licences are stated as understood at the time of writing and are enforced by the automated licence
check (`NFR-MNT-001`); a dependency that fails the check is replaced.

**Every component is fully open source and free of charge:** no proprietary, source-available or
open-core dependency, no licence key, no paid edition
([ADR-0018](adr/0018-open-source-components-only.md)). The only exception is the optional NVIDIA
GPU driver and CUDA libraries, which the operator installs; without a GPU the whole product is open
source.

| Concern | Choice | Licence | Decision |
|---|---|---|---|
| Backend services | Python, FastAPI, Pydantic, SQLAlchemy, Alembic | MIT / BSD | [ADR-0003](adr/0003-python-backend-with-rust-core.md) |
| Performance-critical core | Rust; PyO3 for Python bindings; wasm-bindgen for the browser | MIT / Apache-2.0 | [ADR-0003](adr/0003-python-backend-with-rust-core.md) |
| Analytical engine | DuckDB, Apache Arrow, Parquet | MIT / Apache-2.0 | [ADR-0004](adr/0004-duckdb-and-parquet.md) |
| SQL parsing and dialect translation | SQLGlot | MIT | [ADR-0009](adr/0009-step-model-and-code-round-trip.md) |
| Metadata database | PostgreSQL | PostgreSQL licence | [ADR-0005](adr/0005-postgresql-and-valkey.md) |
| Cache and messaging | Valkey | BSD-3-Clause | [ADR-0005](adr/0005-postgresql-and-valkey.md) |
| Frontend | React, TypeScript, Vite | MIT | [ADR-0006](adr/0006-react-frontend.md) |
| Charts | Apache ECharts | Apache-2.0 | [ADR-0006](adr/0006-react-frontend.md) |
| Code editor | CodeMirror 6 | MIT | [ADR-0006](adr/0006-react-frontend.md) |
| Simultaneous editing | Yjs (browser), yrs (Rust) | MIT | [ADR-0007](adr/0007-crdt-collaboration.md) |
| Notebook execution | Jupyter kernel protocol, ipykernel | BSD-3-Clause | [ADR-0011](adr/0011-jupyter-kernel-protocol.md) |
| Data science libraries in the sandbox | pandas, Polars, NumPy, SciPy, scikit-learn, statsmodels, PyTorch, Matplotlib, Plotly | BSD / MIT | [ADR-0010](adr/0010-sandbox-for-user-code.md) |
| Sandbox isolation | OCI containers, gVisor runtime | Apache-2.0 | [ADR-0010](adr/0010-sandbox-for-user-code.md) |
| Authentication | Keycloak (bundled identity server: local accounts, two-factor, single sign-on brokering); DataLab is an OpenID Connect client | Apache-2.0 | [ADR-0013](adr/0013-authentication.md) |
| Job queue | PostgreSQL-backed queue | PostgreSQL licence | [ADR-0015](adr/0015-job-queue-on-postgresql.md) |
| Reverse proxy and TLS | Caddy | Apache-2.0 | [ADR-0017](adr/0017-docker-compose-first.md) |
| Containers | Docker Engine and Compose plugin (Podman as alternative) | Apache-2.0 | [ADR-0017](adr/0017-docker-compose-first.md) |
| Database drivers | Open-source drivers only for PostgreSQL, MySQL and SQL Server sources | LGPL / MIT | [ADR-0018](adr/0018-open-source-components-only.md) |
| Fonts | Inter, JetBrains Mono | SIL OFL 1.1 | [Design system](../03-ux/design-system.md) |
| Observability | OpenTelemetry, Prometheus metrics format, JSON logs | Apache-2.0 | [deployment.md](deployment.md) |
| Tests | pytest, Vitest, Playwright, cargo test | MIT / Apache-2.0 | Quality phase |

## Requirements that shape the architecture

| Requirement | Consequence |
|---|---|
| 100 million rows, interactive (`NFR-PERF`) | Columnar extracts and an in-process analytical engine; nothing loads a whole dataset in memory or in the browser; all grids are virtualised over server queries |
| Simultaneous editing everywhere (`FR-COLLAB`) | Every document is a CRDT; a dedicated sync service; no document "save" endpoint |
| Every click is code (`FR-CODE`) | Steps are stored as a typed model; code is generated from it and parsed back into it |
| One measure, same number everywhere (`FR-EXPR-008`) | One expression compiler, one semantic query interface used by sheets, dashboards, notebooks and the API |
| User code is untrusted (`NFR-SEC-020`) | All user code in sandboxes on an isolated network; data reaches a sandbox only through the data access API, as the user |
| Row-level security on every path (`FR-WS-042`) | A single choke point: only the query service reads data files |
| Offline, sovereign (`FR-WS-082`, `NFR-OPS-002`) | No external service at run time; all assets and packages bundled or mirrored |

## Technical risks to prototype first

These are verified by short prototypes ("spikes") at the start of milestone M1, before work
packages that depend on them are started. Each spike has a pass criterion; a failure reopens the
related decision record.

| # | Risk | Pass criterion | Decision at stake |
|---|---|---|---|
| S1 | DuckDB on the reference server meets the query targets at 100 million rows with 20 concurrent users | `NFR-PERF-003` and `-004` met on generated data | ADR-0004 |
| S2 | A sheet of 5 million filled cells stays responsive as a CRDT document | Open under 2 s, edit round-trip under 1 s with 10 editors (`NFR-PERF-012`) | ADR-0007 |
| S3 | The Excel-like language, including filter modification and period comparison, compiles to correct SQL | A reference suite of 200 expressions matches hand-computed results | ADR-0008 |
| S4 | The sandbox runtime isolates PyTorch workloads on GPU with acceptable overhead | Training in the sandbox within 10% of unsandboxed speed; escape tests fail | ADR-0010 |
| S5 | Code-to-form parsing is reliable for every graphical step type | Generated code of every step type round-trips; 50 hand edits per type classified correctly | ADR-0009 |
