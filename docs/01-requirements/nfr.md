# Non-functional requirements

All requirements on this page are release `R1` unless marked otherwise.

## Reference environment

Performance targets are measured on this configuration:

| Item | Reference server | Minimum (evaluation) |
|---|---|---|
| CPU | 16 cores | 4 cores |
| Memory | 64 GB | 16 GB |
| Storage | NVMe SSD, 500 GB | SSD, 50 GB |
| GPU | Optional, one NVIDIA GPU with 16 GB memory | None |
| Client | Current and previous major versions of Chrome, Edge, Firefox and Safari; 8 GB memory | Same |
| Reference dataset | 100 million rows, 30 columns of mixed types, stored as an extract | 5 million rows |

The minimum configuration must run every feature; performance targets apply to the reference server.

## Performance — `NFR-PERF`

Durations are the 95th percentile with 20 concurrent active users, unless stated.

| ID | Requirement |
|---|---|
| NFR-PERF-001 | Application start: the home page is usable within 3 s of sign-in. |
| NFR-PERF-002 | Opening a document shows its content within 2 s (dashboards: layout within 2 s, each visual as soon as its query returns). |
| NFR-PERF-003 | An aggregation query (group by up to 3 columns, with filters) on the reference dataset returns within 3 s. |
| NFR-PERF-004 | A dashboard page of 12 visuals on the reference dataset is fully drawn within 5 s without cache, and within 1 s when served from cache. |
| NFR-PERF-005 | A recipe step preview on the default sample appears within 1 s; on full data of the reference dataset within 10 s for non-join steps. |
| NFR-PERF-006 | Scrolling a dataset view or dataframe output shows rows within 300 ms at any position of the reference dataset. |
| NFR-PERF-007 | In a free grid of 1,000,000 filled cells, editing a cell with 10,000 dependents shows the recalculated result within 500 ms. |
| NFR-PERF-008 | Sorting or filtering a dataset view on the reference dataset completes within 3 s. |
| NFR-PERF-009 | A full refresh of the reference dataset from a local CSV file completes within 10 minutes. |
| NFR-PERF-010 | A notebook kernel is ready within 5 s of the first execution request. |
| NFR-PERF-011 | Interface interactions that need no server data (selection, menu, drag) respond within 100 ms. |
| NFR-PERF-012 | A collaborator's change is visible to the others within 1 s (`FR-COLLAB-002`), with 10 simultaneous editors in one document. |
| NFR-PERF-013 | Query memory is bounded: a query that exceeds its memory budget spills to disk or fails with a clear message; it never takes down the service. |
| NFR-PERF-014 | One reference server supports 200 signed-in users, 50 of them active at the same time. |
| NFR-PERF-015 | The performance targets are verified by an automated benchmark suite run before each release. |

## Security — `NFR-SEC`

Detailed in the security phase (`docs/04-security`). These are the binding outcomes.

| ID | Requirement |
|---|---|
| NFR-SEC-001 | All traffic between browser and server, and between DataLab's services, is encrypted with TLS 1.2 or later. |
| NFR-SEC-002 | Stored secrets (connection credentials, workspace secrets, tokens) are encrypted with a key kept outside the database; the key can be rotated. |
| NFR-SEC-003 | Passwords are stored with a memory-hard hash (Argon2id). API tokens are stored hashed. |
| NFR-SEC-004 | Authorisation is enforced on the server for every request and every query, including row-level security (`FR-WS-030`, `FR-WS-042`). |
| NFR-SEC-005 | The application meets level 2 of the OWASP Application Security Verification Standard. |
| NFR-SEC-006 | The web interface sets a strict content security policy, with no inline script and no external origin. |
| NFR-SEC-007 | User-supplied SQL is executed only by the analytical engine or the user's own connection, with the user's rights; it can never reach DataLab's own metadata database. |
| NFR-SEC-008 | All input is validated on the server against a schema. Queries to the metadata database are parameterised. |
| NFR-SEC-009 | Uploaded files are parsed in an isolated process with size and time limits. |
| NFR-SEC-010 | HTML and Markdown produced by users or by code are sanitised before display; notebook outputs are displayed in a sandboxed frame on a separate origin. |
| NFR-SEC-020 | User code (notebook cells, Python steps and expressions, training jobs, model loading) runs in a sandbox: unprivileged container, read-only base image, no access to the host, to other users' sandboxes, or to DataLab's internal services except the data access API; CPU, memory, process, disk and time limits; no network by default. |
| NFR-SEC-021 | A sandbox receives a short-lived credential bound to the running user and document; data access from the sandbox is authorised as that user. |
| NFR-SEC-022 | Outgoing connections from the server (data sources, webhooks, mail, package repository) are limited to destinations allowed by the platform administrator, with protection against requests to internal addresses. |
| NFR-SEC-030 | Dependencies are pinned, scanned for known vulnerabilities in continuous integration, and listed in a software bill of materials published with each release. |
| NFR-SEC-031 | Release artefacts (container images, packages) are signed and reproducible from the tagged source. |
| NFR-SEC-032 | Container images run as a non-root user with a read-only root file system. |
| NFR-SEC-033 | The project publishes a security policy with a private reporting channel, and security fixes are released for the current and previous minor versions. |
| NFR-SEC-034 | A threat model is maintained with the code and reviewed for every change that adds an entry point or a trust boundary. |
| NFR-SEC-035 | Default installation is secure without further configuration: no default password, secrets generated at install, debug features off. |
| NFR-SEC-036 | DataLab is deployed on an internal network: the gateway accepts clients only from address ranges set by the operator (private ranges by default) and publishes no port other than HTTPS and its redirect. |
| NFR-SEC-037 | Data files (extracts, uploads, models, outputs) are not encrypted by DataLab. The product runs unchanged on a volume encrypted by the operating system; the administrator guide documents this and the health check reports whether the volumes are on an encrypted device. |
| NFR-SEC-038 | An inventory of the personal data DataLab stores about its users is kept with the code; nothing outside it is collected; deleting an account removes or pseudonymises every item of it. |
| NFR-SEC-039 | A mapping of every OWASP ASVS level 2 requirement to a DataLab control and an automated test is kept with the code and checked in continuous integration. |
| NFR-SEC-040 | Platform administrators can produce dated access review and evidence reports (accounts, roles, grants, authentication settings, audit verification, backups, versions) for external audits. |
| NFR-SEC-041 | Platform administrators have no implicit access to workspace data; taking administration of a workspace requires a reason, is audited and notifies its administrators. |

## Reliability and data safety — `NFR-REL`

| ID | Requirement |
|---|---|
| NFR-REL-001 | No acknowledged change is lost: an edit confirmed to the user survives a crash of any single service. |
| NFR-REL-002 | Failure of a kernel, training job or query does not affect other users or the application server. |
| NFR-REL-003 | Services restart automatically after a crash and resume queued jobs. |
| NFR-REL-004 | A documented backup procedure covers metadata, extracts, models and secrets; a restore is tested automatically in continuous integration. |
| NFR-REL-005 | With daily backups and continuous archiving of the metadata database, the recovery point is at most 5 minutes for documents and the recovery time at most 1 hour on the reference server. |
| NFR-REL-006 | Upgrades migrate data automatically and can be rolled back to the previous version until the administrator confirms the upgrade. |
| NFR-REL-007 | Every error shown to a user has a plain-language message, a suggested action where one exists, and a reference code that matches a server log entry. |
| NFR-REL-008 | Deployment with redundant application servers for high availability. (R2) |

## Usability and accessibility — `NFR-USE`

| ID | Requirement |
|---|---|
| NFR-USE-001 | A user who knows Excel but has had no training completes the first-dashboard task (upload a CSV, build three visuals and a filter, share) within 20 minutes, in at least 8 of 10 test sessions. |
| NFR-USE-002 | The interface conforms to WCAG 2.2 level AA. |
| NFR-USE-003 | The interface is fully usable from 1280×720 upward; viewing dashboards and published notebooks works from 360 px width. |
| NFR-USE-004 | All interface text comes from translation files; English and French are complete in R1. Dates, numbers and currencies follow the user's regional setting. |
| NFR-USE-005 | The same action has the same name, icon and position in every module, as defined by the design system (`docs/03-ux`). |
| NFR-USE-006 | Destructive actions ask for confirmation or can be undone. |
| NFR-USE-007 | Any operation longer than 1 s shows progress; longer than 10 s can be cancelled. |
| NFR-USE-008 | Each module provides sample data and a guided first-use tour that can be dismissed and replayed. |
| NFR-USE-009 | Help for the current screen opens inside the application and works offline. |
| NFR-USE-010 | The interface works in the last two major versions of Chrome, Edge, Firefox and Safari. |

## Operations — `NFR-OPS`

| ID | Requirement |
|---|---|
| NFR-OPS-001 | Installation on one machine with Docker Compose takes a single documented command and under 15 minutes on the minimum configuration, images already downloaded. |
| NFR-OPS-002 | The platform installs and runs with no internet access, from an archive of images and packages. |
| NFR-OPS-003 | All configuration is by environment variables or one configuration file, documented with defaults. |
| NFR-OPS-004 | Each service exposes health and readiness checks, structured logs (JSON) and metrics in Prometheus format. |
| NFR-OPS-005 | Requests are traceable across services by a correlation identifier (OpenTelemetry). |
| NFR-OPS-006 | Supported hosts: Linux x86-64 and ARM64. Windows and macOS are supported for evaluation through Docker Desktop. |
| NFR-OPS-007 | A Helm chart for Kubernetes. (R2) |
| NFR-OPS-008 | An administrator guide covers installation, configuration, backup, restore, upgrade, monitoring and troubleshooting. |

## Maintainability and openness — `NFR-MNT`

| ID | Requirement |
|---|---|
| NFR-MNT-001 | The source is licensed AGPL-3.0-or-later; every dependency has a compatible licence, checked automatically. |
| NFR-MNT-002 | Automated tests cover at least 80% of lines of backend and frontend code, and every `R1` requirement is covered by at least one automated test that cites its identifier. |
| NFR-MNT-003 | Every user-facing flow in [user-stories.md](user-stories.md) has an automated end-to-end test. |
| NFR-MNT-004 | Code follows the conventions in `docs/06-quality`, enforced by formatters, linters and type checkers in continuous integration. |
| NFR-MNT-005 | Public APIs are versioned; a breaking change needs a new version and a documented migration. |
| NFR-MNT-006 | Document file formats (`FR-VER-005`) are documented and versioned, with automatic migration of older versions. |
| NFR-MNT-007 | Extension points (connectors, later visuals and cell types) have a documented, stable interface. |
| NFR-MNT-008 | Architecture decisions are recorded as decision records in `docs/02-architecture/adr`. |
