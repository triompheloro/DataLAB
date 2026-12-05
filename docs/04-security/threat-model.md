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

## Review against milestone M1

Reviewed on 2026-12-05 by WP-M1-24 (`NFR-SEC-034`): each threat whose control belongs to M1 was
read against the code and linked to the tests that prove it. Tests are named `path::test`, in
`tests/security` unless a path says otherwise; the nightly runs them (development phase,
[ci-cd.md](../06-quality/ci-cd.md)). "Checked" means the control exists as written and a passing
test shows it; every difference found is in the last column and in the list below the table.

| Threat | M1 control checked | Tests | Result |
|---|---|---|---|
| T-NET-01 | Lockout with growing waits, common-password list, two-factor settings of the realm | `test_identity_server.py::test_setting_brute_force_protection`, `::test_setting_password_policy`, `::test_setting_two_factor`, `::test_an_account_is_locked_after_five_failures_without_revealing_it` | Checked; differences D1, D2 |
| T-NET-02 | HttpOnly session cookie, policy on every response, sanitiser | `test_browser_policy.py::test_every_response_carries_the_headers_and_the_policy`, `test_sign_in.py::test_the_session_cookie_has_exactly_the_specified_attributes`, `test_sanitiser.py::test_every_payload_of_the_corpus_is_neutralised` | Checked |
| T-NET-03 | SameSite cookie, forgery token, `Origin` check | `test_sign_in.py::test_a_state_changing_request_without_the_forgery_checks_is_refused`, `test_sign_in.py::test_a_token_of_another_session_is_refused` | Checked |
| T-NET-04 | TLS on every hop, HSTS, only 443 and 80 published | `test_network_exposure.py::test_only_443_and_80_are_published_on_ipv4_and_80_only_redirects`, `::test_the_api_accepts_only_its_callers_over_tls`, `::test_postgres_accepts_each_role_only_from_its_service_over_tls`, `::test_valkey_needs_tls_a_certificate_of_the_installation_and_its_password` | Checked; difference D3 |
| T-NET-05 | Hashed storage, scope, expiry, revocation, last use, address binding | `test_api_tokens.py::test_the_value_is_returned_once_and_only_its_hash_is_kept`, `::test_a_token_bound_to_an_address_range_works_only_from_it`, `::test_revoked_expired_malformed_or_unknown_tokens_get_the_same_refusal`, `::test_a_read_token_is_refused_on_a_state_changing_operation` | Checked |
| T-NET-06 | Per-address and per-user rate limits, one-megabyte body limit, bounded request fields | `test_rate_limits.py::test_a_token_over_its_limit_is_refused_until_the_next_minute`, `::test_sign_in_is_limited_per_address`, `test_browser_policy.py::test_a_body_over_one_megabyte_is_refused_by_the_gateway_as_a_problem`, `test_request_bounds.py::test_every_request_string_and_list_is_bounded` | Checked for M1; query admission control comes with M2 (`NFR-PERF-013`) |
| T-NET-07 | One sign-in error for unknown email and wrong password; "not found" for what the caller cannot see; UUID identifiers | `test_identity_server.py::test_setting_one_sign_in_error_for_unknown_email_and_wrong_password`, `test_authz_matrix.py::test_each_persona_gets_the_status_of_its_row` (the rows give 404 to a session without access) | Checked |
| T-NET-08 | `frame-ancestors 'none'` on every response | `test_browser_policy.py::test_every_response_carries_the_headers_and_the_policy` | Checked; the embed route and its allow-list do not exist before M3 |
| T-NET-09 | Sign-out ends the identity server's session | `test_sign_in.py::test_signing_out_sends_the_browser_to_end_the_identity_servers_session`, `test_identity_server.py::test_after_signing_out_the_identity_server_asks_for_the_password_again` | Checked |
| T-API-01, T-API-02 | Every operation declares a permission; an undeclared route stops the start; lookups scoped by workspace in the same query (row-level security) | `test_authz_matrix.py::test_each_persona_gets_the_status_of_its_row`, `::test_an_undeclared_route_keeps_the_application_from_starting`, `test_authz_rls.py::test_a_scoped_transaction_sees_only_its_workspaces` | Checked |
| T-API-05 | Parameterised queries; the lint refuses SQL built from values | `tools/tests/test_sql_strings.py::test_sql_built_from_values_is_reported`, `test_request_bounds.py::test_every_request_string_and_list_is_bounded` | Checked (user SQL, `NFR-SEC-007`, comes with M2) |
| T-API-08 | Document token, schema validation of updates, revocation | the 66 tests citing `T-API-08`, among them `test_document_revocation.py::test_a_member_removed_from_the_workspace_loses_their_session` and `crates/dl-sync/tests/auth.rs::a_first_message_that_is_not_auth_closes_with_4400_t_api_08` | Checked |
| T-API-10 | Sanitiser and a policy without inline script | `test_sanitiser.py::test_fuzz_any_input_comes_out_within_the_allow_list`, `test_browser_policy.py::test_no_policy_names_another_origin_and_the_application_allows_no_inline_code` | Checked for the rich text M1 has; Markdown cells and HTML outputs come with M5 |
| T-API-11 | Audit entry with user, address, object and outcome, in the action's transaction; hash chain | `test_audit.py::test_an_action_and_its_entry_commit_together_or_not_at_all`, `::test_changing_any_field_of_any_entry_is_detected_at_its_sequence` | Checked |
| T-API-15 | TLS 1.3 and a client certificate on the sync service's listeners; `Origin` check | `test_sync_listener.py::test_the_listeners_answer_only_the_gateway_and_the_probe_over_tls`, `::test_a_foreign_or_missing_origin_is_refused_at_the_gateway` | Checked |
| T-API-16 | Own login role of the sync service, nothing else | `test_sync_listener.py::test_the_sync_services_role_is_a_member_of_datalab_sync_and_holds_nothing_else` | Checked |
| T-SBX-01 | Unprivileged, read-only, no capability, no host mount; the 13 checks | `test_sandbox_escape.py::test_check_1_the_sandbox_cannot_become_root_or_gain_a_capability` to `::test_check_13_none_of_the_known_container_escape_proofs_of_concept_succeeds` | Checked under runc only; fails under gVisor (D4) |
| T-SBX-02 | Internal networks with no route; the listener is the only reachable service | `test_sandbox_escape.py::test_check_4_a_sandbox_reaches_the_listener_and_no_internal_service_or_other_sandbox`, `test_sandbox_escape_stack.py::test_ac2_a_sandbox_reaches_the_listener_and_no_service_of_the_installed_stack` | Checked; the nightly, not continuous integration, runs them (D5) |
| T-SBX-03 | Sandbox token bound to user, workspace, object and sandbox, 15 minutes | `test_sandbox_listener.py::test_a_sandbox_token_is_bound_to_user_workspace_object_and_sandbox_for_15_minutes`, `test_sandbox_escape_stack.py::test_check_6_the_listener_refuses_no_token_an_expired_token_and_another_sandboxs_token` | Checked; no data operation exists before M2 (checks 7 and 8) |
| T-SBX-04 | No network by default | `test_sandbox_escape.py::test_check_5_a_sandbox_resolves_and_reaches_nothing_outside` | Checked; the egress allow-list (`FR-NB-044`) comes with M5 |
| T-SBX-07 | Process, memory and disk limits | `test_launcher_containers.py::test_a_fork_bomb_is_held_to_the_process_limit`, `test_sandbox_escape.py::test_check_9_a_sandbox_at_its_memory_process_or_disk_limit_is_stopped_alone` | Checked; quotas per workspace come with M2 |
| T-SBX-12 | Separate networks and scratch volumes; no secret in a new sandbox | `test_sandbox_escape.py::test_check_12_a_new_sandbox_holds_no_secret_in_its_image_environment_or_scratch` | Checked; GPU memory is spike S4 (partial) |
| T-LCH-01 | Fixed templates, no pass-through | `services/launcher/tests/test_templates.py::test_a_value_outside_the_template_is_refused`, `services/launcher/tests/test_launcher_app.py::test_a_request_outside_the_template_is_refused_and_starts_nothing` | Checked |
| T-LCH-02 | Only the launcher holds the runtime socket; mutual authentication | `test_launcher_callers.py::test_only_the_launcher_has_the_container_runtime_socket`, `::test_only_the_certificates_of_the_callers_authority_are_served` | Checked |
| T-LCH-03 | Images by digest from a registered table | `services/launcher/tests/test_service.py::test_an_unregistered_image_creates_nothing`, `services/launcher/tests/test_settings.py::test_an_image_that_is_not_a_pinned_digest_is_refused` | Checked; signed release images (`NFR-SEC-031`) come with M8 |
| T-SRC-01 | Envelope encryption of stored secrets | `services/common/tests/test_envelope.py::test_a_dump_without_the_master_key_reveals_nothing`, `tests/integration/test_encryption_keys.py::test_a_stored_secret_is_not_in_a_dump_of_the_database` | Checked for the mechanism and for connections: `tests/integration/test_connections.py::test_credentials_are_stored_only_encrypted`, `::test_no_response_log_or_audit_entry_holds_a_credential`, `tests/integration/test_connection_databases.py::test_no_response_log_or_audit_entry_of_a_real_connection_holds_the_credentials`. Residual: a driver may echo what it is given, so messages are scrubbed of the user and password and the drivers' loggers are silenced; a new driver needs the log scan |
| T-SRC-02 | Outgoing guard: allow-list, address check at connect time, redirects | `services/common/tests/test_egress.py::test_a_name_resolving_to_an_internal_address_is_refused`, `::test_a_redirect_to_a_refused_address_is_refused`, `::test_a_second_resolution_that_differs_is_never_made`, `tests/integration/test_connections.py::test_a_destination_the_guard_forbids_is_refused_and_never_connected_to`, `::test_an_allowed_name_that_resolves_to_an_internal_address_is_refused`, `services/query/tests/test_connectors.py::test_a_server_that_routes_the_login_elsewhere_is_refused`, `::test_the_server_is_named_by_its_own_name_whatever_host_the_driver_gives` | Checked for HTTP and for source databases. Residual: the drivers (pg8000, PyMySQL, python-tds) open their own sockets to the address given, so the lint `network_clients.py` does not see them; a driver that reconnects elsewhere on a server's request (python-tds routing) is wrapped to refuse it, and a new driver must be reviewed for the same |
| T-SRC-05 | Signature, issuer, audience, nonce and state of the identity token; groups only from the configured claim | `test_sign_in.py::test_an_identity_token_that_fails_a_check_is_refused`, `::test_a_token_with_no_signature_is_refused`, `::test_a_replayed_code_is_refused`, `::test_groups_of_the_claim_are_the_users_federated_groups` | Checked |
| T-STO-03 | Hash chain, daily checkpoints with an anchor | `test_audit.py::test_removing_an_entry_is_detected`, `::test_a_forged_checkpoint_is_detected`, `::test_removing_the_newest_entries_with_their_checkpoints_is_detected` | Checked for the mechanism; difference D6 |
| T-STO-05 | Pinned versions, vulnerability scan, licence check | `tools/tests/test_audit_deps.py::test_high_vulnerability_with_a_fix_blocks_and_moderate_only_warns`, `tools/tests/test_licence_check.py::test_a_licence_outside_the_allow_list_is_refused_and_named` | Checked for pins and scan; SBOM and signed releases come with M8 |
| T-STO-06 | Master key on its own volume with restrictive permissions; rotation | `test_envelope.py::test_master_keys_are_refused_when_missing_unreadable_or_exposed`, `tests/operations/test_rotation.py::test_a_rotation_interrupted_at_every_step_resumes_and_loses_nothing` | Checked; the key in backups comes with the backup command (M8) |

The other threats (`T-API-03`, `-04`, `-06`, `-07`, `-09`, `-12`, `-13`, `-14`, `T-SBX-05`, `-06`,
`-08`, `-09`, `-10`, `-11`, `T-SRC-03`, `-04`, `T-STO-01`, `-02`, `-04`) have their controls in
later milestones; they are reviewed when their work packages add the entry point.

Differences found:

- **D1** (`T-NET-01`): "the user and administrators are informed" of a lockout is not built; it
  needs notifications that no M1 work package provides (issue #28, open). Residual risk: Medium
  until decided.
- **D2** (`T-NET-01`): the per-address limit of ten attempts a minute covers the API's sign-in
  start, not the identity server's own pages (issue #25, open); the account lockout still applies.
- **D3** (`T-NET-04`): the HSTS header is `max-age=31536000` without `includeSubDomains`; ASVS 5.0
  level 2 (V3.4.1) asks for the subdomains too. Specification question in the milestone report.
- **D4** (`T-SBX-01`): the escape suite passes with the development runtime (runc) but 12 of its
  19 checks fail under gVisor (`DL_ESCAPE_RUNTIME=gvisor`, runsc): #237, defect D-2 of the
  milestone report. Spike S4
  could not measure GPU sandboxes under gVisor (partial), so the residual risk stays Medium.
- **D5** (`T-SBX-02`): the table says the network tests run in continuous integration; during the
  development phase they run locally and in the nightly (ci-cd.md).
- **D6** (`T-STO-03`): continuous forwarding to an external collector (`FR-WS-054`) is not built;
  residual risk is Medium until it is.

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
