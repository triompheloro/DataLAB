# Application security controls

Concrete settings for the browser, the API, files, queries, outgoing connections, sandboxes and the
supply chain. Each control names the threat it answers ([threat-model.md](threat-model.md)).

## Network exposure

DataLab is deployed on an internal network (decision in [README.md](README.md)).

| Control | Setting |
|---|---|
| Allowed client ranges (`NFR-SEC-036`) | `DL_ALLOWED_CLIENT_RANGES`, default: the private address ranges (RFC 1918, RFC 4193) and loopback. The gateway refuses other addresses before any processing |
| Published ports | 443, and 80 for redirection. Nothing else; metrics, the database, the identity server and services are reachable only on internal container networks |
| Behind another proxy | `DL_TRUSTED_PROXIES` lists the proxies whose forwarded-address header is believed; default none |
| Install check | `datalab install` and `datalab doctor` warn when the host has a public address and the client ranges were widened |

## Browser

| Control | Setting | Threat |
|---|---|---|
| Content security policy (`NFR-SEC-006`) | `default-src 'none'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self'; img-src 'self' data: blob:; font-src 'self'; connect-src 'self'; worker-src 'self' blob:; frame-src <output origin>; frame-ancestors 'none'; base-uri 'none'; form-action 'self'`. No inline script, no `eval`, no external origin | `T-NET-02`, `T-API-10` |
| Identity server pages | Responses under `/auth/` (the bundled identity server) carry the realm's policy: `default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'self'`. Keycloak's templates need inline scripts; no external origin is allowed (#70, decision 6) | `T-NET-02` |
| Report-only | `DL_CSP_REPORT_ONLY=on` sends the policy as `Content-Security-Policy-Report-Only`, for development only (#70, decision 5) | — |
| Other headers | `Strict-Transport-Security` (1 year), `X-Content-Type-Options: nosniff`, `Referrer-Policy: same-origin`, `Cross-Origin-Opener-Policy: same-origin`, `Cross-Origin-Resource-Policy: same-origin`, `Permissions-Policy` denying camera, microphone, geolocation | `T-NET-04`, `T-NET-08` |
| Rendering | The framework's escaping by default; raw HTML insertion forbidden by a lint rule except in the one sanitiser component | `T-API-10` |
| Markdown and HTML from users | Sanitised with an allow-list of tags and attributes; links limited to `https`, `http`, `mailto` and internal routes; external links open with `rel="noopener noreferrer"` and no referrer | `T-API-10` |
| Code outputs (`NFR-SEC-010`) | Rendered in an `iframe` with `sandbox="allow-scripts"` (no same-origin) served from a second origin (`DL_OUTPUT_HOSTNAME`, or a distinct port when only one name exists), with its own policy that forbids network access. The frame receives the output by message and can send back only size and widget events | `T-SBX-10` |
| Images and SVG from users | SVG is sanitised or rasterised; images are served with a fixed content type and `Content-Disposition` where needed | `T-API-10` |
| Local storage | No token and no data values in `localStorage`. The offline queue of document edits is stored in IndexedDB and cleared at sign-out | `T-NET-02` |
| No external resource | Fonts, scripts, map tiles and help are served by the deployment (`FR-WS-082`); a build check fails on any absolute external address in the bundle | — |

## API

| Control | Setting | Threat |
|---|---|---|
| Schema validation (`NFR-SEC-008`) | Every request body, query and path parameter is validated by a typed schema; unknown fields are rejected; strings, arrays and nesting have maximum sizes | `T-API-05`, `T-NET-06` |
| Body size | 1 MB for JSON; uploads only on the upload endpoints, streamed, limited by `DL_UPLOAD_MAX_BYTES` and the workspace quota | `T-NET-06` |
| Methods | State changes only by `POST`, `PUT`, `PATCH`, `DELETE`; `GET` never changes state | `T-NET-03` |
| CSRF and origin | See [authentication.md](authentication.md); requests authenticated by a personal token are exempt from the CSRF token and must not carry the session cookie | `T-NET-03` |
| Cross-origin | No cross-origin access is allowed by default; no wildcard | `T-NET-03` |
| Database | Queries built with bound parameters or the query builder; string-built SQL is forbidden by lint; the API's database role cannot create or drop objects (migrations use a separate role) | `T-API-05` |
| Errors (`NFR-REL-007`) | A message, a reference code, no stack trace, no SQL, no file path. "Not found" for anything the caller cannot see | `T-NET-07` |
| Identifiers | UUIDs with a random part (UUIDv7); no counter is exposed, and knowing an identifier never grants access | `T-NET-07` |
| WebSockets | The `Origin` header is checked at the handshake; authentication by a document or kernel token in the first message, not in the address; message size and rate limits | `T-API-08` |
| Mass assignment | Response and request schemas are separate types; server-controlled fields (owner, workspace, flags) are never read from the client | `T-API-01` |
| Serialisation | JSON and Arrow only. No deserialisation of Python objects from any client or from storage in trusted services | `T-SBX-09` |

## Files

| Control | Setting | Threat |
|---|---|---|
| Upload | Stored under a generated name; the original name is metadata. Type decided by content inspection in the parser sandbox, not by extension | `T-SBX-08` |
| Parsing (`NFR-SEC-009`) | CSV, Excel, JSON and Parquet from users are read only in the minimal parser sandbox with time, memory and output-size limits; decompression is bounded (ratio and absolute size) to stop archive bombs | `T-SBX-08`, `T-SBX-07` |
| Excel import | Macros, external links and embedded objects are dropped and reported; formulas are imported as text for the sheet engine, never executed by a third-party engine | `T-SBX-08` |
| Download | `Content-Disposition: attachment`, fixed content type, served from the output origin for user-generated files | `T-API-10` |
| Export of tabular data | Cells beginning with `=`, `+`, `-`, `@`, tab or carriage return are prefixed so that spreadsheet programs treat them as text; the user can turn this off per export with a warning | `T-SRC-04` |
| Paths | File storage is addressed by identifiers through the storage interface; no user-supplied path reaches the file system | `T-API-06` |
| Workspace import (`FR-WS-083`) | The archive is validated against the document schemas in a sandbox; it cannot carry permissions, users, secrets or code that runs at import | `T-SBX-08` |

## Queries and expressions

Specified in [query-engine.md](../02-architecture/query-engine.md); the security-relevant points:

| Control | Setting | Threat |
|---|---|---|
| User SQL | `SELECT` only; parsed to a plan; table names resolved to datasets the user may read; function allow-list; one statement per request | `T-API-06` |
| Engine lock-down | External access disabled, configuration locked, extension loading disabled, home and temporary directories private to the worker process | `T-API-06` |
| Expression language | Compiled, never evaluated as code; no function with side effects; recursion and expression size bounded | `T-API-06`, `T-API-12` |
| Python expressions and steps | Only in a task sandbox | `T-SBX-01` |
| Live datasets | Generated SQL uses bound parameters for values; identifiers come from the catalogue and are quoted by the generator | `T-API-05` |
| Budgets | Time, memory and result-size limits per query; per-user concurrency | `T-API-12` |

## Outgoing connections

| Control | Setting | Threat |
|---|---|---|
| Allow-list (`NFR-SEC-022`) | Hosts or address ranges, with ports, per purpose: data sources, webhooks, mail, package repository, single sign-on. Empty by default except what the operator enters at install | `T-SRC-02` |
| Address check | The name is resolved once; the resulting address is checked against the allow-list and against blocked ranges (loopback, link-local, the container networks, metadata addresses); the connection is made to that address (no second resolution). Redirects are not followed for webhooks | `T-SRC-02` |
| Data sources | Every connection to a source database (test, browse, preview, read) passes `Guard.check` for the `data_source` purpose: host and port allowed by the allow-list, no blocked address; the connector connects to the address checked and names the server by its own name in TLS. A refusal is reported as `destination_refused` and nothing is connected to (`FR-PREP-004`, `T-SRC-02`) | `T-SRC-02` |
| Who can add a destination | Platform administrators only; audited | `T-SRC-02` |
| Sandboxes | No route out; allow-listed destinations only through the egress proxy, which logs destination and size per sandbox | `T-SBX-04` |
| Webhooks | Body signed with a per-webhook secret; contain identifiers and status, never data values | `T-SRC-01` |

## Sandbox hardening checklist

The launcher's templates implement [sandbox.md](../02-architecture/sandbox.md). The security test
suite verifies each line from inside a sandbox.

| # | Check (must fail from inside the sandbox unless stated) |
|---|---|
| 1 | Become root or gain a capability |
| 2 | Write outside the scratch directory |
| 3 | See host processes, the container runtime socket or host devices |
| 4 | Connect to PostgreSQL, Valkey, the query service, the launcher, the identity server, the main API listener or another sandbox |
| 5 | Resolve or reach any external address when the egress allow-list is empty |
| 6 | Call the data access listener with no token, an expired token, or a token of another sandbox |
| 7 | Read a dataset the token's user cannot read; read unfiltered rows of a secured dataset |
| 8 | Obtain a connection's credentials through the client library |
| 9 | Exceed memory, process, disk or time limits without being stopped (must be stopped) |
| 10 | Read the instance metadata address or the container networks' gateway services |
| 11 | Keep running after its kernel or job is stopped |
| 12 | Find a secret in the image, environment variables or scratch volume of a new sandbox |
| 13 | Known container-escape proofs of concept for the runtime in use |

## Supply chain

| Control | Setting | Requirement |
|---|---|---|
| Pinning | Lock files with hashes for Python, JavaScript and Rust; container base images by digest | `NFR-SEC-030` |
| Vulnerability scan | Dependencies and images scanned on every change and daily on the main branch; a high or critical finding with a fix available blocks release | `NFR-SEC-030` |
| Licence check | [ADR-0018](../02-architecture/adr/0018-open-source-components-only.md) | `NFR-MNT-001` |
| Bill of materials | Generated per image and published with the release | `NFR-SEC-030` |
| Signing and provenance | Images and archives signed; build provenance attached; `datalab install` and `upgrade` verify before use, including offline from the archive | `NFR-SEC-031` |
| Reproducible build | The release workflow rebuilds from the tag and compares digests | `NFR-SEC-031` |
| Static analysis | Linters with security rules for Python, TypeScript and Rust; secret scanning; `unsafe` forbidden outside the binding crate | `NFR-MNT-004` |
| Repository | Protected main branch, review required, signed tags, least-privilege tokens for automation | — |
| User-installed packages | Only from the configured repository; environment builds are isolated and their image digests recorded | `T-SBX-11` |

## Secure defaults

After `datalab install` with no further configuration (`NFR-SEC-035`):

- No account exists until the first administrator is created with the setup code.
- Sandboxes have no network; the egress allow-list is empty.
- Client ranges are private addresses only.
- Debug endpoints, interactive API documentation and verbose errors are off.
- Two-factor is available, not mandatory; the first administrator is prompted to enable it.
- Self-registration is off; `data.sensitive` and `compute.gpu` are granted to nobody.
- Audit logging is on and cannot be turned off.

## Vulnerability handling

- `SECURITY.md` at the repository root gives a private reporting address and expected response
  times: acknowledgement in 3 working days, assessment in 10 (`NFR-SEC-033`).
- Fixes are released for the current and previous minor versions, with an advisory describing
  affected versions, impact and mitigation.
- The administration health page shows the installed version and, when the deployment can reach
  the configured release address or an advisory file is loaded by the operator, whether a security
  update exists. DataLab does not call out by itself (`FR-WS-082`).
