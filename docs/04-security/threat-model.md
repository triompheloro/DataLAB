# Threat model

Maintained with the code and reviewed for every change that adds an entry point or a trust
boundary (`NFR-SEC-034`). Method: data-flow diagram with trust boundaries, then STRIDE per
boundary (Spoofing, Tampering, Repudiation, Information disclosure, Denial of service, Elevation of
privilege).

## Assets

| # | Asset | Why it matters |
|---|---|---|
| A1 | Business data: extracts, uploads, query results, notebook outputs | The reason DataLab exists; may hold personal or confidential data |
| A2 | Access rules: permissions, row-level security rules, sensitive-column flags | Changing them silently discloses A1 |
| A3 | Secrets: connection credentials, workspace secrets, the master key, service credentials | Give access to source databases and to everything encrypted |
| A4 | Accounts and sessions | Impersonation gives the victim's access |
| A5 | Documents: recipes, models, sheets, dashboards, notebooks, trained models | Intellectual work; a tampered measure or model gives wrong decisions |
| A6 | Audit log | Evidence; worthless if it can be altered |
| A7 | The server and its availability | Shared by the whole organisation |

## Actors

| Actor | Starting position | In scope |
|---|---|---|
| Outsider on the internal network | Can reach the gateway, no account | Yes |
| Viewer | Signed in, read access to some documents | Yes |
| Editor | Signed in, can write expressions, SQL and Python, upload files | Yes — the main adversary, because DataLab runs their code |
| Workspace administrator | Manages one workspace | Yes, for other workspaces and the platform |
| Compromised account | Any of the above after phishing or token theft | Yes |
| Malicious content | A file, a dataset value, a model file or a package crafted to attack whoever opens it | Yes |
| Compromised data source or identity provider | Returns hostile data or claims | Partly: hostile data yes; a compromised identity provider can impersonate anyone and is out of scope |
| Anonymous internet attacker | No route to the server | Out of scope by deployment decision; web controls still apply |
| Platform operator with root on the host | Full control | Out of scope: cannot be defended against by the application |
| Attacker with physical access to disks or backups | Reads storage | Accepted risk for data files (see below); secrets and backups of secrets stay encrypted |

## Data flow and trust boundaries

```mermaid
flowchart LR
    subgraph TB0 [Internal network - untrusted]
        user([Browser])
        srcdb[(Source databases)]
        cidp[(Company identity provider)]
    end

    subgraph TB1 [Server - edge]
        gw[Gateway]
    end

    subgraph TB2 [Server - internal services, trusted]
        api[API service]
        sync[Sync service]
        query[Query service]
        worker[Worker]
        kc[Identity server]
        launcher[Launcher]
        pg[(PostgreSQL)]
        vk[(Valkey)]
        fs[(File storage)]
        sec[(Secrets volume)]
    end

    subgraph TB3 [Server - sandbox network, hostile]
        sbx[Sandboxes: user code,<br/>file parsing, model loading]
    end

    subgraph TB4 [Host]
        rt{{Container runtime}}
    end

    user -->|1 HTTPS| gw
    gw -->|2| api
    gw -->|3 WebSocket| sync
    gw -->|4 sign-in pages| kc
    api -->|5| pg
    api -->|6| query
    query -->|7| fs
    query -->|8 SQL| srcdb
    kc -->|9| cidp
    api -->|10| launcher
    launcher -->|11| rt
    rt -->|12 creates| sbx
    sbx -->|13 data access API,<br/>sandbox token| api
    api -->|14 kernel messages| sbx
    api -->|15| sec
    worker -->|16| query
    api --> vk
    sync --> pg
```

| Boundary | Between | What crosses | Enforced by |
|---|---|---|---|
| B1 | Internal network → gateway | Every browser and API request | TLS, allowed client ranges, size limits, session or token |
| B2 | Gateway → internal services | Authenticated requests | Schema validation, security context, service credentials |
| B3 | Internal services → sandboxes | Code to run, data requested by that code, files to parse | Sandbox isolation, sandbox token, output filter |
| B4 | Launcher → container runtime | Container creation | Fixed templates, typed interface, no pass-through options |
| B5 | Query service → source databases | Generated or user SQL, credentials | Per-connection credentials, destination allow-list, read-only use |
| B6 | Server → disk and backups | All stored data | File permissions; encryption for secrets only |

## Threats and controls

Each threat lists the controls that answer it and where they are specified. Residual risk is
`Low` when the controls are complete and tested, `Medium` when the threat depends on a control
whose strength is being validated or on operator behaviour.

### B1 — Browser and network

| ID | STRIDE | Threat | Controls | Residual |
|---|---|---|---|---|
| T-NET-01 | S | Password guessing or credential stuffing against sign-in | Lockout and slow-down in the identity server (`FR-WS-004`); common-password list (`FR-WS-002`); two-factor (`FR-WS-003`) | Low |
| T-NET-02 | S | Session theft through script injection | HttpOnly cookie; strict content security policy (`NFR-SEC-006`); sanitised output (`NFR-SEC-010`) | Low |
| T-NET-03 | S | Cross-site request forgery from another internal site | SameSite cookie, CSRF token, origin check ([application-security.md](application-security.md)) | Low |
| T-NET-04 | I, T | Eavesdropping or tampering on the network | TLS 1.2+ everywhere (`NFR-SEC-001`), HSTS | Low |
| T-NET-05 | S | Stolen personal API token used from elsewhere | Hashed storage, scope, expiry, revocation, last-used display (`FR-WS-007`); optional address binding | Medium |
| T-NET-06 | D | Flood of requests or oversized bodies | Rate limits per address and per user; body size limits at the gateway; query admission control | Low |
| T-NET-07 | I | Enumeration of users, objects or data through error messages or timing | Uniform sign-in error; "not found" for objects the caller cannot see; identifiers that cannot be enumerated (UUID) | Low |
| T-NET-08 | S | Clickjacking of the application | `frame-ancestors 'none'` except the embed route, which has its own allow-list | Low |
| T-NET-09 | S | On a shared computer, the next person signs in as the previous user through the identity server's session left open after sign-out | Sign-out ends the identity server's session, or the next sign-in asks for `prompt=login` ([authentication.md](authentication.md), "Sign-out (#89)") | Low |

### B2 — API, documents and queries

| ID | STRIDE | Threat | Controls | Residual |
|---|---|---|---|---|
| T-API-01 | E | A user reads or changes an object they have no right to by calling the API directly | Deny by default; every `service.py` function takes a security context; authorisation matrix tests on every endpoint ([authorization.md](authorization.md)) | Low |
| T-API-02 | E | Insecure direct object reference across workspaces | Every lookup is scoped by workspace and permission in the same query; no trust in identifiers from the client | Low |
| T-API-03 | I | Row-level security bypass through a path that forgets it (export, sheet formula, API, batch prediction, cache) | One choke point: only the query service reads data; rewrite on scans; cache key after the rewrite (`FR-WS-042`, `-045`) | Low |
| T-API-04 | I | Inferring hidden rows or masked columns through aggregates, filters, joins or error messages | Filters and joins on masked columns rejected; row-level security applied before any aggregation; totals computed only on visible rows | Medium |
| T-API-05 | T, E | SQL injection into the metadata database | Parameterised queries only (`NFR-SEC-008`); user SQL never reaches PostgreSQL (`NFR-SEC-007`) | Low |
| T-API-06 | E, I | User SQL reads server files, the network or other datasets through engine functions | Parse to a plan, function allow-list, locked-down DuckDB connection ([query-engine.md](../02-architecture/query-engine.md)) | Low |
| T-API-07 | I | Laundering secured data: a recipe or notebook publishes an unsecured copy | Derived datasets are private to their author and flagged until an administrator sets rules (`FR-WS-046`); lineage shows the origin | Medium |
| T-API-08 | T | A collaborator sends malformed or forged document updates through the sync service | Document token per document and permission; server-side schema validation of every update; read-only tokens cannot write ([collaboration.md](../02-architecture/collaboration.md)). A Yjs client id in an update is not bound to a connection, as Yjs defines it: a writer can use an id another client has used, so that the other client's later changes are taken for ones already held and are not stored (it can only harm the documents the writer may edit, and it is visible in the history). Awareness ids are bound per connection (`realtime.md`) | Low |
| T-API-15 | S, E | A client other than the gateway reaches the sync service's listeners directly (a compromised container, a call without TLS, a page of another origin) | The WebSocket and probe listeners speak TLS 1.3 only and require a client certificate of the callers' authority, which only the gateway and the container's own health probe hold; the gateway and the service both check `Origin` (`https://<DL_HOSTNAME>`); the internal network has no route from outside; every connection still needs a document token ([realtime.md](../05-api/realtime.md), "Common rules") | Low |
| T-API-16 | E, T | The sync service, which handles every document and never holds a private key, is used to read or change more than documents | A login role of its own, `datalab_sync_login`, member of `datalab_sync`, which can do only the statements of the document tables, the sessions, the audit inbox and the token public keys (#158, decision 6); TLS with a client certificate whose name is the role; no signing key, no master key, no access to the storage volume; read-only root file system, non-root, no capability (`NFR-SEC-032`) | Low |
| T-API-09 | E | Editing a shared measure or recipe to exfiltrate data visible to more privileged viewers | Queries always run as the viewer, never as the author, except scheduled jobs which run as their owner (`FR-WS-061`); publishing is audited | Low |
| T-API-10 | I | Stored script in a name, description, Markdown cell or data value runs in another user's browser | Output encoding by default; sanitiser for Markdown and HTML; content security policy without inline script | Low |
| T-API-11 | R | A user denies an export or a permission change | Audit log with user, address, object and outcome; hash chain ([audit.md](audit.md)) | Low |
| T-API-12 | D | An expensive query, recalculation or export starves other users | Time and memory budgets, per-user concurrency, priority to interactive queries (`NFR-PERF-013`) | Low |
| T-API-13 | E | Abuse of "view as another user" | Read-only, platform or workspace administrators only, audited, visible banner (`FR-WS-037`) | Low |
| T-API-14 | I | Data exposed through a shared document to someone without rights on the dataset | Double check of document and dataset permission (`FR-WS-035`) | Low |

### B3 — Sandboxes

| ID | STRIDE | Threat | Controls | Residual |
|---|---|---|---|---|
| T-SBX-01 | E | Container escape to the host | gVisor, non-root, no capabilities, no host mounts, read-only image ([sandbox.md](../02-architecture/sandbox.md)); escape test suite | Medium (GPU sandboxes may use the fallback runtime — spike S4) |
| T-SBX-02 | E, I | Code reaches internal services (PostgreSQL, Valkey, query service, launcher, identity server) | Sandbox network with no route; only the data access listener is reachable; network tests in continuous integration | Low |
| T-SBX-03 | I | Code reads another user's data by calling the data access API | Sandbox token bound to user, workspace and object, 15 minutes; every call authorised as that user (`NFR-SEC-021`) | Low |
| T-SBX-04 | I | Data exfiltration to the outside | No network by default; egress only to allow-listed destinations through a proxy (`FR-NB-044`); export permission and audit for downloads | Medium (an editor allowed to export can always take what they can read) |
| T-SBX-05 | I | In a shared notebook, a co-editor reads variables loaded with another editor's wider access | Per-runner token swap; notice when editors have different access; variables in memory are a documented limit | Medium |
| T-SBX-06 | I | Secrets printed to outputs or logs | Secrets fetched by name; values masked by the output filter (`FR-NB-046`) | Medium (masking is best effort against deliberate encoding) |
| T-SBX-07 | D | Fork bomb, memory or disk exhaustion, endless job | Process, memory, disk and wall-clock limits; quotas per workspace | Low |
| T-SBX-08 | E | Malicious uploaded file exploits a parser | Parsing in a minimal sandbox with size and time limits; only Parquet leaves it (`NFR-SEC-009`) | Low |
| T-SBX-09 | E | Malicious model file executes code when loaded | Safe formats preferred; "contains code" flag; loading only in a sandbox (`FR-ML-087`) | Low |
| T-SBX-10 | T | Hostile kernel output attacks the browser (script, oversized output, forged messages) | Gateway validates message types and sizes, sanitises HTML; rich output in a sandboxed frame on a separate origin (`NFR-SEC-010`) | Low |
| T-SBX-11 | E | Malicious package installed into an environment | Builds in a build sandbox; packages only from the configured repository; environments built by administrators or allowed editors; image digest recorded | Medium |
| T-SBX-12 | I | One sandbox observes another through shared resources | No shared volume or network; separate GPU assignment; GPU memory cleared between jobs | Medium (side channels on shared hardware are not addressed) |

### B4 — Launcher and container runtime

| ID | STRIDE | Threat | Controls | Residual |
|---|---|---|---|---|
| T-LCH-01 | E | A request makes the launcher start a privileged container or mount the host | Fixed templates per sandbox kind; inputs limited to an environment id and numbers within quota; no pass-through of runtime options | Low |
| T-LCH-02 | E | A compromised web-facing service uses the runtime socket | Only the launcher mounts the socket; launcher accepts only mutually authenticated calls from the API service and worker | Low |
| T-LCH-03 | T | A tampered environment image is run | Images referenced by digest from the environments table; release images signed and verified at install (`NFR-SEC-031`) | Low |

### B5 — Data sources and outgoing connections

| ID | STRIDE | Threat | Controls | Residual |
|---|---|---|---|---|
| T-SRC-01 | I | Connection credentials read from the database, logs, exports or the browser | Envelope encryption; write-only in the interface; never logged; never sent to sandboxes (`FR-NB-045`) | Low |
| T-SRC-02 | E | Server-side request forgery: a connection, webhook or package URL targets an internal address | Destination allow-list; resolution and address check at connect time; internal ranges and service names blocked (`NFR-SEC-022`) | Low |
| T-SRC-03 | T | DataLab is used to modify a source database | Connectors issue read statements only; documentation requires a read-only database account; "use connection" permission | Medium (depends on the account the operator provides) |
| T-SRC-04 | T | Hostile values from a source (formula injection in exports, markup in cells) | Values are data, never markup; CSV and Excel exports neutralise leading formula characters | Low |
| T-SRC-05 | S | Forged identity provider response or group claim | Signature, issuer, audience, nonce checked; groups only from the configured claim; back-channel over TLS | Low |

### B6 — Storage, backups and supply chain

| ID | STRIDE | Threat | Controls | Residual |
|---|---|---|---|---|
| T-STO-01 | I | Theft or copy of the data disk | None in DataLab (decision); file permissions; operator may encrypt the volume (`NFR-SEC-037`) | **Accepted** |
| T-STO-02 | I | Theft of a backup | Secrets inside backups stay encrypted and need the operator's passphrase; data files in the backup are in clear | **Accepted** for data files |
| T-STO-03 | T | Audit log altered by someone with database access | Hash chain, signed daily checkpoints, continuous forwarding to an external collector (`FR-WS-052`, `-054`) | Low when forwarding is configured, Medium otherwise |
| T-STO-04 | T | Tampered extract or model file on disk | Files are immutable and addressed with their digest recorded in PostgreSQL; digest verified when a model is loaded | Low |
| T-STO-05 | T, E | Compromised dependency or build | Pinned versions, vulnerability scan, software bill of materials, signed and reproducible releases (`NFR-SEC-030`, `-031`) | Medium |
| T-STO-06 | I | Loss of the master key makes secrets unrecoverable; leak of it exposes them | Key on a separate volume with restrictive permissions; included, encrypted, in backups; rotation command | Low |

## Accepted risks

Decisions taken knowingly; each is shown to the operator in the administrator guide and on the
system health page.

| # | Risk | Reason | What the operator can do |
|---|---|---|---|
| R1 | Data files are readable by anyone who obtains the disk, a disk image or a backup (`T-STO-01`, `T-STO-02`) | Product decision: no encryption of data files, to keep full query speed and simple operations | Encrypt the storage volume and the backup destination with the operating system; restrict physical and administrative access |
| R2 | A platform operator with root on the host can read everything | Inherent to self-hosting | Limit who has host access; forward the audit log off the host |
| R3 | The deployment assumes an internal network; exposing the gateway to the internet is unsupported | Product decision | Keep the server behind the organisation's firewall or VPN; the allowed client ranges refuse other addresses |
| R4 | An editor with export permission can take away any data they can read | Legitimate use cannot be distinguished from exfiltration | Grant export sparingly; review the audit log |
| R5 | Co-editors of a notebook share the kernel's memory (`T-SBX-05`) | Required by simultaneous editing of notebooks | Do not co-edit notebooks between people with different data access; the notebook warns |
| R6 | GPU sandboxes may run with weaker isolation than gVisor (`T-SBX-01`) | Depends on spike S4 | Grant GPU use only to trusted editors; the health page shows the isolation level |
| R7 | Statistical inference on secured data (`T-API-04`) is reduced, not eliminated | Small-group suppression is not in R1 | Design rules so that groups are not too small; mark columns sensitive |

## Review

The model is reviewed when a work package adds: a network listener, a new kind of token, a new
sandbox kind, a connector, a file format parser, or an outgoing connection. The reviewer adds or
updates the `T-` entries and the tests that cite them.
