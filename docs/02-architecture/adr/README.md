# Architecture decision records

Format and rules: [ADR-0001](0001-record-architecture-decisions.md). Status values: Accepted, Superseded.

| # | Decision | Status |
|---|---|---|
| [0001](0001-record-architecture-decisions.md) | Record architecture decisions | Accepted |
| [0002](0002-modular-services.md) | A small set of services, not microservices | Accepted |
| [0003](0003-python-backend-with-rust-core.md) | Python backend with a Rust core | Accepted |
| [0004](0004-duckdb-and-parquet.md) | DuckDB and Parquet as the analytical engine | Accepted |
| [0005](0005-postgresql-and-valkey.md) | PostgreSQL for metadata, Valkey for disposable state | Accepted |
| [0006](0006-react-frontend.md) | React and TypeScript for the web application | Accepted |
| [0007](0007-crdt-collaboration.md) | CRDT documents for simultaneous editing | Accepted |
| [0008](0008-expression-language.md) | One Excel-like expression language, implemented in Rust, compiled to SQL | Accepted |
| [0009](0009-step-model-and-code-round-trip.md) | Typed step model with generated code and syntax-tree matching | Accepted |
| [0010](0010-sandbox-for-user-code.md) | All user code runs in gVisor-isolated containers started by a dedicated launcher | Accepted |
| [0011](0011-jupyter-kernel-protocol.md) | Jupyter kernel protocol for notebook execution | Accepted |
| [0012](0012-native-experiment-tracking.md) | Experiment tracking and model registry built into DataLab | Accepted |
| [0013](0013-authentication.md) | Bundled Keycloak identity server; DataLab is an OpenID Connect client with server-side sessions | Accepted |
| [0014](0014-authorisation-in-the-query-path.md) | Security context and plan-level enforcement of data access | Accepted |
| [0015](0015-job-queue-on-postgresql.md) | Background jobs queued in PostgreSQL | Accepted |
| [0016](0016-file-storage-interface.md) | Immutable files on a local volume behind a storage interface | Accepted |
| [0017](0017-docker-compose-first.md) | Docker Compose on one server for R1 | Accepted |
| [0018](0018-open-source-components-only.md) | Only fully open-source components, with no paid edition required | Accepted |
