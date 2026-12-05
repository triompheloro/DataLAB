# Resource catalogue

Every operation of the HTTP API, grouped by module. Paths are relative to `/api/v1`. Rules common
to all are in [conventions.md](conventions.md).

Columns:

- **Requires** — the permission level on the object (`view`, `edit`, `manage`), a workspace role,
  a capability, or `platform admin` ([authorization.md](../04-security/authorization.md)).
  `signed in` means any authenticated user; results are always filtered to what the caller may see.
- **Audit** — the event written ([audit.md](../04-security/audit.md)); `—` for reads that are not
  in the catalogue.
- Operations returning **202** start a job.

## Session and profile

| Operation | Purpose | Requires | Audit |
|---|---|---|---|
| `GET /auth/start` | Redirect to the identity server (`FR-WS-001`) | — | — |
| `GET /auth/callback` | Complete sign-in, create the session | — | `auth.sign_in` |
| `POST /auth/logout` | End the session, and give the address that ends the identity server's session (authentication.md, "Sign-out") | signed in | `auth.sign_out` |
| `POST /auth/reauthenticate` | Start a fresh authentication for sensitive actions | signed in | `auth.sign_in` |
| `GET /me` | Profile, preferences, workspaces, platform flag | signed in | — |
| `PATCH /me` | Display name, language, regional format, theme, density (`FR-NAV-006`, `-007`) | signed in | — |
| `GET /me/sessions`, `DELETE /me/sessions/{id}` | List and revoke own sessions (`FR-WS-005`) | signed in | `auth.session_revoked` |
| `GET /me/tokens`, `POST /me/tokens`, `DELETE /me/tokens/{id}` | Personal API tokens (`FR-WS-007`); the value is returned once, on creation | signed in, recent authentication to create | `auth.token_created`, `auth.token_revoked` |
| `GET /me/recent`, `GET /me/favourites`, `PUT /me/favourites/{object_id}`, `DELETE /me/favourites/{object_id}` | Home page content (`FR-NAV-001`) | signed in | — |
| `GET /me/notifications`, `POST /me/notifications/read` | Notification list (`FR-COLLAB-009`, `FR-WS-064`) | signed in | — |
| `POST /me/data-export` (202) | Export own personal data (`FR-WS-084`) | signed in | `privacy.export_requested` |
| `POST /me/deletion-request` | Ask for account deletion (`FR-WS-084`) | signed in | `privacy.deletion_requested` |
| `GET /events` | Server event stream ([realtime.md](realtime.md)) | signed in | — |

## Users and groups

| Operation | Purpose | Requires | Audit |
|---|---|---|---|
| `GET /users`, `GET /users/{id}` | Directory: id, name, email, status. Non-administrators see only people who share a workspace with them. A platform administrator also gets `administration`: origin, groups and last sign-in (#132) | signed in | — |
| `POST /users/invitations` | Invite a user (`FR-WS-020`) | platform admin | `user.invited` |
| `PATCH /users/{id}` | Attributes. The platform flag follows the realm role `platform-admin` and is changed at the identity server (authentication.md, "User"; #57, decision 17) | platform admin | `user.attribute_changed` |
| `POST /users/{id}/deactivate`, `/reactivate` | (`FR-WS-021`) | platform admin | `user.deactivated`, `user.reactivated` |
| `POST /users/{id}/reassign` | Give every object of the user to another active user; body names the new owner (`FR-WS-021`, #57) | platform admin | `object.owner_changed` |
| `DELETE /users/{id}` | Delete with reassignment of objects; body names the new owner ([privacy.md](../04-security/privacy.md)) | platform admin | `user.deleted`, `privacy.deletion_completed` |
| `GET /groups`, `POST /groups`, `PATCH /groups/{id}`, `DELETE /groups/{id}` | Groups (`FR-WS-020`) | platform admin to change | `group.created`, `group.deleted` |
| `GET /groups/{id}/members` | The members of a local or federated group (#132) | platform admin | — |
| `PUT /groups/{id}/members/{user_id}`, `DELETE …` | Membership | platform admin | `group.member_added`, `group.member_removed` |

## Workspaces

| Operation | Purpose | Requires | Audit |
|---|---|---|---|
| `GET /workspaces`, `GET /workspaces/{id}` | Workspaces the caller belongs to | member | — |
| `POST /workspaces` | Create (`FR-WS-022`) | allowed to create | `workspace.created` |
| `PATCH /workspaces/{id}` | Name, description; the default theme comes with dashboard themes (#57) | workspace admin | `settings.changed` |
| `DELETE /workspaces/{id}` | Delete | workspace admin, recent authentication | `workspace.deleted` |
| `GET /workspaces/{id}/members`, `PUT /workspaces/{id}/members/{principal_id}`, `DELETE …` | Members and roles (`FR-WS-023`) | workspace admin to change | `workspace.member_added`, `workspace.role_changed`, `workspace.member_removed` |
| `GET /workspaces/{id}/capabilities`, `PUT /workspaces/{id}/capabilities` | Capability defaults per role and grants (`FR-WS-033`) | workspace admin | `workspace.capability_changed` |
| `GET /workspaces/{id}/quotas`, `PUT …` | Quotas (`FR-WS-025`) | read: workspace admin; write: platform admin | `workspace.quota_changed` |
| `GET /workspaces/{id}/usage` | Storage and compute against quotas (`FR-WS-026`) | workspace admin | — |
| `GET /workspaces/{id}/secrets`, `PUT /workspaces/{id}/secrets/{name}`, `DELETE …` | Secrets: names and dates only are readable (`FR-NB-046`) | `secret.manage` | `secret.created`, `secret.replaced`, `secret.deleted` |
| `GET /workspaces/{id}/recycle-bin`, `POST /objects/{id}/restore`, `DELETE /objects/{id}/purge` | Recycle bin (`FR-VER-004`) | editor (own) or workspace admin | `object.restored`, `object.purged` |
| `POST /workspaces/{id}/export` (202), `POST /workspaces/import` (202) | Archive export and import (`FR-WS-083`) | workspace admin | `workspace.exported`, `workspace.imported` |
| `POST /workspaces/{id}/take-administration` | Platform administrator joins as administrator, with a reason (`NFR-SEC-041`) | platform admin | `workspace.admin_taken` |
| `GET /workspaces/{id}/audit` | Audit entries of the workspace (`FR-WS-053`) | workspace admin | — |

## Catalogue: folders, objects, search

| Operation | Purpose | Requires | Audit |
|---|---|---|---|
| `GET /folders?workspace_id=&parent_id=` | The sub-folders the caller may view, of a folder or of the root (`FR-NAV-002`, #63) | signed in | — |
| `GET /folders/{id}`, `POST /folders`, `PATCH /folders/{id}`, `DELETE /folders/{id}` | Folders (`FR-NAV-002`); only an empty folder is deleted, at most ten levels, never into itself (#63) | view / editor / manage | `object.created`, `object.renamed`, `object.moved`, `object.deleted` |
| `GET /objects` | List by workspace, folder, type, tag, owner (`FR-NAV-004`) | signed in | — |
| `GET /objects/{id}` | The common envelope of any object | view | — |
| `PATCH /objects/{id}` | Name, description, tags, folder (move), owner, restricted flag (`FR-WS-038`) | edit; manage for move, owner and restricted | `object.renamed`, `object.details_changed`, `object.moved`, `object.owner_changed`, `object.restricted_changed` |
| `DELETE /objects/{id}` | To the recycle bin; refused with the list of dependents unless `force` after display (`FR-LIN-003`) | manage | `object.deleted` |
| `POST /objects/{id}/duplicate` | Copy, optionally to another folder or workspace | view on source, editor on target | `object.created` |
| `GET /objects/{id}/permissions`, `PUT /objects/{id}/permissions` | Direct grants (`FR-WS-032`, `-034`) | manage | `permission.granted`, `permission.revoked`, `object.shared_outside` |
| `GET /folders/{id}/permissions`, `PUT /folders/{id}/permissions` | Direct grants on a folder, inherited by its content (`FR-WS-032`, #63); `PUT` replaces the list, to members of the workspace | manage | `permission.granted`, `permission.revoked` |
| `GET /objects/{id}/access` | "Who can access this", with reasons (`FR-WS-036`) | manage | — |
| `GET /objects/{id}/lineage` | Upstream and downstream graph, limited to visible nodes (`FR-LIN-001`, `-002`) | view | — |
| `GET /objects/{id}/dependents` | Documents that would break (`FR-LIN-003`) | view | — |
| `GET /search` | Global search by name, description, tag, column name (`FR-NAV-003`) | signed in | — |
| `GET /objects/{id}/comments`, `POST /objects/{id}/comments`, `PATCH /comments/{id}`, `POST /comments/{id}/resolve`, `DELETE /comments/{id}` | Comment threads anchored to an element id (`FR-COLLAB-008`) | view | — |

## Documents

Common to recipes, data models, sheets, dashboards, notebooks and experiments.

| Operation | Purpose | Requires | Audit |
|---|---|---|---|
| `POST /documents` | Create a document of a kind in a folder, optionally from a template or a source object | editor | `object.created` |
| `GET /documents/{id}/content` | Materialised content; `version=published` (the default, and all a viewer may read), `draft`, or a version number. Before the first publication, and for a number that does not exist, 404 | view (published) / edit (draft, history) | — |
| `PUT /documents/{id}/content` | Replace the draft from a script; validated, merged as one change | edit | — |
| `POST /documents/{id}/token` | Document token for the sync channel ([realtime.md](realtime.md)); the body names the access, `read` or `write`; a browser session only | view (read token) / edit (write token) | — |
| `GET /documents/{id}/versions`, `POST /documents/{id}/versions` | History, newest first, paged, with each version's number, kind (`automatic` cut by the sync service, `named`), name, authors and time, and the number of the published version; `POST {name}` records the draft as it is now as a named version, 201 (`FR-VER-001`) | edit | `object.details_changed` (`fields: [version_name]`) for the `POST` |
| `GET /documents/{id}/versions/{n}/diff?against=m` | Structured comparison: what differs from `m` (a number, `draft` or `published`) to version `n`, as `{changes: [{path, change}]}` with `change` one of `added`, `removed`, `changed` and `path` an anchor (`FR-VER-002`) | edit | — |
| `POST /documents/{id}/versions/{n}/restore` | Restore as a new version (`FR-VER-002`): the draft takes the content of version `n`, nothing of the history is removed. The sync service, the only writer of a draft, does it: the answer is 202 with the command `{id, kind, state, version, reason}` in state `pending`; 404 when version `n` does not exist | edit | `object.version_restored` (`version`) |
| `GET /documents/{id}/commands/{command_id}` | State of a restore or a discard: `pending` until the sync service has handled it, then `done` with `version`, the number of the version it made, or `failed` with a stable `reason` (`version_not_found`, `too_large`, or a rule of the document schema); the draft is then unchanged. 404 for another document's command | edit | — |
| `POST /documents/{id}/validate` | Problems that would block publishing, as `{problems: [{path, code}]}`; the kind's own check, none in M1 | edit | — |
| `POST /documents/{id}/publish` | Publish the current draft (`FR-VER-003`): a new version marked published that viewers and dependent documents read, the draft untouched; 422 with the problems when the kind's validation fails; 202 when the kind's effect started a refresh that is not finished. The event `document.published` follows the commit | edit | `object.published` |
| `POST /documents/{id}/discard-changes` | Return the draft to the published version (`FR-VER-003`, `FR-COLLAB-010`): a restore of that version, answered as a restore is (202 and the command); every connected editor follows. 404 before the first publication | edit | `object.version_restored` (`version`: the published one) |
| `GET /documents/{id}/files` | Export in the text file format, as an archive ([file-format.md](file-format.md), `FR-VER-005`) | edit, and `data.export` if data is included | `data.exported` when data is included |
| `POST /documents/import` | Import from the text file format | editor | `object.created` |
| `GET /documents/{id}/script` | Whole recipe or notebook as one script (`FR-CODE-008`) | edit | — |

## Connect and prepare

| Operation | Purpose | Requires | Audit |
|---|---|---|---|
| `GET /connector-types` | Available connectors with their configuration schema (`FR-PREP-011`): `{items: [{id, name, config_schema}]}`, one per directory of `datalab_query/connectors` that defines a connector (`postgres`, `mysql`, `sqlserver`) | signed in | — |
| `POST /connections` (201) | Create a connection (`FR-PREP-004`): `{workspace_id, folder_id?, name, description?, connection_type, settings: {host, port, database, tls: {verify?, ca_certificate?}}, credentials: {user, password}}`. It is tested first (as `POST /connections/test`) and saved only if the test succeeds: 422 with `/credentials`, `/settings/host` or `/settings/tls` and `connection_test_failed` (the driver's message is read with the test), `/settings/host` and `destination_refused` when the outgoing guard refuses the destination, `/settings/tls/ca_certificate` and `invalid_certificate`, `/connection_type` and `unknown_connection_type`. The answer is the connection below; the credentials are sealed by the secrets envelope and never returned | editor | `object.created` (object type `connection`), `connection.created` (`connection_type`), and `connection.tls_verification_disabled` when `tls.verify` is false |
| `GET /connections/{id}` | `{id, workspace_id, connection_type, settings, has_credentials, created_at, updated_at}`; `settings.tls` is `{verify, ca_certificate?}`. No credential, in this or any answer (`FR-PREP-006`). Its name and description are those of the object (`GET /objects/{id}`, `PATCH /objects/{id}`) | view | — |
| `PATCH /connections/{id}` | `{settings?, credentials?: {user?, password?}}`, at least one: the new values are tested, and replace the stored ones only if the test succeeds. Changing the host, port, database or TLS settings needs `credentials` with both `user` and `password` again (422, `/credentials` and `credentials_required`), so that stored credentials are never sent to a new destination; a new user or password alone keeps the other (the refusals of the creation, and 409 when the connection changed meanwhile). `connection.tls_verification_disabled` follows only when verification goes from on to off | edit | `connection.changed` (`connection_type`), `connection.tls_verification_disabled` |
| `POST /connections/test` | Test a connection that is not saved (`FR-PREP-005`): `{workspace_id, connection_type, settings, credentials}`. Always 200 once the caller may: `{ok: true, latency_ms, table_count}` or `{ok: false, code, message}`, `code` one of `unreachable`, `authentication_failed`, `tls_failed`, `timeout`, `failed`, `destination_refused`, and `message` the driver's own words with the credentials removed | editor | — |
| `POST /connections/{id}/test` | The same for a saved connection, with its stored credentials | `connection.use` | `connection.used` |
| `GET /connections/{id}/schemas` | `{items: [{name}]}` | `connection.use` | `connection.used` |
| `GET /connections/{id}/tables?schema=…` | `{items: [{name, kind}]}`, `kind` `table` or `view`; `schema` is required | `connection.use` | `connection.used` |
| `GET /connections/{id}/tables/{name}/columns?schema=…` | `{items: [{name, type, nullable, position}]}`; 404 when the table or view is not in the source | `connection.use` | `connection.used` |
| `GET /connections/{id}/tables/{name}/preview?schema=…&limit=…` | The first rows, `limit` 1 to 1000 (default 100): `{columns: [{name, type}], rows: [[…]]}`. A decimal, an integer beyond 2^53, a date or a time is its exact text, bytes are base64: nothing is rounded | `connection.use` | `connection.used` |

The use of a connection is audited once per user, connection and five-minute window (`window_start` in seconds, `query_count`, `row_count`); a refusal is a denied `connection.used`. A source that cannot be reached when browsing is a 503, a table it does not have a 404, a destination the guard no longer allows a 422 (`destination_refused`).

| `POST /uploads` (201) | Declare a file to upload: `{workspace_id, filename, size_bytes}`. 413 above `DL_UPLOAD_MAX_BYTES` (default 5 GiB). The answer gives `part_bytes` (each part but the last has exactly that size) and `part_count`. The name is metadata; the file is stored under a generated name | editor | `object.created` (object type `upload`) |
| `PUT /uploads/{id}/parts/{n}` (204) | One part, `n` from 1, as `application/octet-stream` (415 otherwise), streamed to the storage and exactly the size it must be (413 above, 422 below); sending a part again replaces it, so a failed part is sent again | uploader | — |
| `POST /uploads/{id}/complete` | Join the parts into the raw file. 422 lists each part that is missing or of the wrong size (`/parts/{n}`), so that a client that lost its place sends only those; completing twice gives the same answer | uploader | `object.details_changed` (`fields: [state]`) |
| `POST /uploads/{id}/inspect` | Detected format, delimiter, encoding, header, column types, first rows, in a parser sandbox; the optional body holds the overrides below, so that the preview shows a choice before it is kept. Nothing is stored. 409 until the upload is complete | uploader | — |
| `POST /uploads/{id}/parse` | Read the file in a parser sandbox with the overrides below and keep the Parquet file it writes (`uploads/{workspace}/{id}/parsed.parquet`), in place of an earlier parse; the answer holds the columns, the first rows, the row count and the Parquet size. The service only ever reads Parquet after this (`NFR-SEC-009`) | uploader | `object.details_changed` (`fields: [state, columns, row_count]`) |
| `POST /uploads/{id}/replace` | `{replaces}`: this parsed upload takes the place of the upload `replaces` as a source when its columns have the same names, types and order, so that what is built on the source is not rebuilt (`FR-PREP-010`); otherwise 422 lists the differences (`/columns/{name}`: `column_removed`, `column_added`, `column_type_changed`; `/columns`: `column_order_changed`) | uploader | `object.details_changed` (`fields: [source]`) |
| `GET /datasets/{id}` | Dataset details: columns, tags, storage mode, current version, statistics | view | — |
| `PATCH /datasets/{id}/columns/{name}` | Display name, description, format, sensitive and personal tags (`FR-PREP-068`, `FR-WS-085`) | edit; workspace admin for sensitive | `dataset.sensitive_changed` |
| `GET /datasets/{id}/profile` | Column profiles of the current version (`FR-PREP-025`) | view | — |
| `POST /datasets/{id}/refresh` (202) | Refresh now (`FR-PREP-063`, `-065`) | edit | `job.run` |
| `GET /datasets/{id}/refreshes` | Refresh history | view | — |
| `GET /datasets/{id}/versions`, `POST /datasets/{id}/purge` | Extract versions; purge old versions and caches (`FR-WS-088`) | view / manage | `object.purged` |
| `PATCH /datasets/{id}/settings` | Storage mode (extract or live, `FR-PREP-061`), incremental key, retention rule (`FR-WS-087`), access through documents (`FR-WS-035`) | manage | `dataset.access_through_documents_changed`, `settings.changed` |
| `GET /datasets/{id}/security-rules`, `PUT /datasets/{id}/security-rules` | Row-level security rules (`FR-WS-040`) | workspace admin | `rls.rule_created`, `rls.rule_changed`, `rls.rule_deleted` |
| `POST /datasets/{id}/security-rules/preview` | Row counts visible to a given user | workspace admin | `admin.view_as_started` |
| `POST /datasets/{id}/release-derived` | Lift the "derived from secured data" restriction (`FR-WS-046`) | workspace admin | `dataset.derived_released` |
| `POST /recipes/{id}/preview` | Rows and profiles after a step of the draft (`FR-PREP-021`, `-022`); see [data-queries.md](data-queries.md) | edit | `data.read` |
| `GET /recipes/{id}/pushdown` | The query sent to the source (`FR-PREP-027`) | edit | — |
| `GET /step-types` | Catalogue of step types with parameter schemas and form descriptions ([steps.md](steps.md)) | signed in | — |
| `POST /steps/generate`, `POST /steps/match` | Code from parameters; parameters from edited code (`FR-CODE-005`, `-006`) | signed in | — |

### Parsing an upload

The body of `inspect` and `parse` is the same and every field is optional; each one replaces what was
detected (`FR-PREP-002`, `-003`):

| Field | Applies to | Meaning |
|---|---|---|
| `format` | all | `csv`, `tsv`, `excel`, `parquet` or `json`; by default decided from the file's content, never its name |
| `encoding` | CSV, TSV, JSON | `utf-8`, `utf-8-sig`, `utf-16`, `utf-16-le`, `utf-16-be`, `windows-1252` or `iso-8859-1` |
| `delimiter`, `quote` | CSV, TSV | One character among `,` `;` tab `|`; the quote character `"`, `'`, or empty for none |
| `header_row` | CSV, TSV, Excel | The row, from 1, that names the columns, the rows above it being skipped; 0 for none (`column_1`, `column_2`…) |
| `column_types` | all but Parquet | `{column: integer, float, boolean, date, datetime or text}`; a value that does not fit is an error with its row and column |
| `sheet`, `table`, `range` | Excel | The sheet by name, a named table, or cells such as `B2:D20` (a table and a range are exclusive) |

A field that does not apply to the file's format is refused, not ignored. An error of the file is a 422 whose
`errors` entry has the parser's `code`, and as `path` a JSON Pointer into the file: `/file`, or
`/file/rows/{row}/columns/{name}` where the row (of the sheet for Excel, of the record otherwise, the header
counted) and the column are known; never a value. A file the sandbox stopped at its limits (memory, time,
size, decompression) is `parse_limit`; an unreachable launcher is 503. Macros, external links and embedded
objects of a workbook are not read and are reported in `warnings`. Excel values are the ones Excel stored,
never calculated here: a formula with no stored value gives an empty cell and the warning
`uncalculated_formulas`. The `.xls` reader cannot tell an error cell (`#DIV/0!`) from an empty one, so
the cell is imported empty and every `.xls` carries the warning `xls_errors_not_distinguished`. A number
that a 64-bit float cannot hold exactly (more than 15 significant digits, or a whole number beyond 2^53
beside decimals) is never rounded: the column stays text, with the warning `mixed_types` where it mixed
kinds. An upload that has replaced another, or been replaced, is not parsed again (409). The messages of
the warning codes are under `warnings` in the message files.

## Data model and expressions

| Operation | Purpose | Requires | Audit |
|---|---|---|---|
| `GET /models/{id}/fields` | Published field list for authors: datasets, columns, measures, hierarchies, hidden flags (`FR-MODEL-014`) | view | — |
| `POST /models/{id}/suggest-relationships` | Proposed relationships (`FR-MODEL-005`) | edit | — |
| `POST /models/{id}/check-relationship` | Verify a cardinality against the data (`FR-MODEL-004`) | edit | `data.read` |
| `POST /models/{id}/rename` | Rename a column or measure everywhere it is used (`FR-MODEL-019`) | edit, and edit on affected documents | `object.renamed` |
| `POST /expressions/check` | Parse and type-check an expression in a given context; diagnostics, completions (`FR-EXPR-009`, `-010`) | view on the context | — |
| `GET /expressions/functions` | Function library with signatures and documentation ([expression-language.md](expression-language.md)) | signed in | — |
| `POST /query/semantic`, `/query/rows`, `/query/sql`, `/query/batch`, `POST /query/{id}/cancel` | Data queries ([data-queries.md](data-queries.md), `FR-MODEL-022`) | view on the data, see that page | `data.read` |
| `POST /exports` (202) | Export a query result or a document as CSV, Excel, Parquet, PDF or image | `data.export` | `data.exported` |

## Sheets and dashboards

Editing goes through the sync channel; these operations serve readers, scripts and exports.

| Operation | Purpose | Requires | Audit |
|---|---|---|---|
| `GET /sheets/{id}/values?range=Tab!A1:D20` | Calculated values of a range, server-side | view | `data.read` |
| `PUT /sheets/{id}/values` | Write values or formulas to a range from a script | edit | — |
| `POST /sheets/import` (202) | Create a sheet from an `.xlsx` file | editor | `object.created` |
| `GET /dashboards/{id}/pages/{page}/queries` | The batch of queries of a page, for the given filter state | view | — |
| `GET /dashboards/{id}/bookmarks`, `POST …`, `DELETE …` | Saved filter states (`FR-DASH-048`) | view (own), edit (shared) | — |
| `GET /themes`, `POST /themes`, `PATCH /themes/{id}` | Dashboard themes (`FR-DASH-009`) | view / editor | — |

## Notebooks

| Operation | Purpose | Requires | Audit |
|---|---|---|---|
| `GET /notebooks/{id}/kernel` | Kernel state, environment, resources, who is attached | view | — |
| `POST /notebooks/{id}/kernel/start`, `/stop`, `/restart`, `/interrupt` | Kernel control (`FR-NB-003`) | edit + `code.run` | `code.kernel_started`, `code.kernel_stopped` |
| `POST /notebooks/{id}/kernel/token` | Kernel token for the kernel channel ([realtime.md](realtime.md)) | edit + `code.run` | — |
| `GET /notebooks/{id}/outputs/{output_id}` | A stored output; dataframe outputs are queried through `/query/rows` with the output as source (`FR-NB-007`) | view | — |
| `POST /notebooks/{id}/run` (202) | Run the whole notebook as a job, with parameters | edit + `code.run` | `code.job_started` |
| `GET /environments`, `GET /environments/{id}` | Environments and their packages (`FR-NB-041`, `-042`) | signed in | — |
| `POST /environments` (202), `DELETE /environments/{id}` | Build or remove an environment | `environment.build` | `environment.built` |

## Machine learning

| Operation | Purpose | Requires | Audit |
|---|---|---|---|
| `POST /experiments/{id}/inspect-target` | Data problems for a target and features (`FR-ML-003`) | edit | `data.read` |
| `GET /experiments/{id}/runs` | Runs with parameters and final metrics; filter and sort by any of them | view | — |
| `POST /experiments/{id}/runs` (202) | Start a training run or a hyperparameter search (`FR-ML-036`); resources in the body | edit + `code.run`, `compute.gpu` if a GPU is asked | `code.job_started` |
| `GET /runs/{id}` | Parameters, metrics summary, environment digest, dataset version, code (`FR-ML-060`) | view | — |
| `GET /runs/{id}/metrics?keys=…&max_points=…` | Metric series, down-sampled on request | view | — |
| `GET /runs/{id}/artifacts`, `GET /runs/{id}/artifacts/{path}` | Artifacts | view | — |
| `POST /runs/{id}/rerun` (202) | Reproduce from recorded code, data version and environment (`FR-ML-061`) | edit + `code.run` | `code.job_started` |
| `GET /experiments/{id}/compare?runs=a,b,c` | Parameter differences, metric table, curves (`FR-ML-063`) | view | — |
| `POST /registered-models/import` (202) | Import a model file trained elsewhere, with a declared schema; inspected in a sandbox (`FR-ML-086`) | `model.register` | `model.registered` |
| `POST /runs/{id}/stop` | Stop and keep the best checkpoint (`FR-ML-043`) | edit | `code.job_ended` |
| `DELETE /runs/{id}` | Delete a run not referenced by a registered version | edit | `object.deleted` |
| `POST /registered-models` , `POST /registered-models/{id}/versions` | Register a run's model | `model.register` | `model.registered` |
| `GET /registered-models/{id}`, `GET /registered-models/{id}/versions/{n}` | Versions with schema, metrics, lineage, "contains code" flag | view | — |
| `POST /registered-models/{id}/versions/{n}/stage` | Change stage | `model.promote` | `model.stage_changed` |
| `GET /registered-models/{id}/versions/{n}/files` | Download model files (ONNX where available, `FR-ML-085`) | view + `data.export` | `model.downloaded` |
| `POST /registered-models/{id}/versions/{n}/predict` (202) | Batch prediction on a dataset into a dataset | view on model and input, editor on target folder, `code.run` | `prediction.batch_run` |

## Jobs and schedules

| Operation | Purpose | Requires | Audit |
|---|---|---|---|
| `GET /jobs`, `GET /jobs/{id}`, `GET /jobs/{id}/logs` | Own jobs; all jobs of a workspace for its administrators (`FR-WS-062`) | owner or workspace admin | — |
| `POST /jobs/{id}/cancel`, `POST /jobs/{id}/retry` | | owner or workspace admin | `job.run` |
| `GET /schedules`, `POST /schedules`, `PATCH /schedules/{id}`, `DELETE /schedules/{id}` | Schedules on a refresh, a notebook run or a batch prediction (`FR-WS-060`) | manage on the target | `schedule.created`, `schedule.changed`, `schedule.deleted` |
| `POST /schedules/{id}/pause`, `/resume`, `/run-now` | | manage on the target | `schedule.changed`, `job.run` |
| `GET /webhooks`, `POST /webhooks`, `DELETE /webhooks/{id}` | Outgoing webhooks to allowed destinations (`FR-WS-065`) | workspace admin | `settings.changed` |

## Platform administration

All require `platform admin` and the `admin` token scope.

| Operation | Purpose | Audit |
|---|---|---|
| `GET /admin/settings`, `PATCH /admin/settings` | Platform settings, including job hours and concurrency (`FR-WS-066`) and the privacy notice (`FR-WS-089`) | `settings.changed` |
| `GET /admin/auth`, `PATCH /admin/auth`, `POST /admin/auth/test` | Authentication settings, written to the identity server | `auth_settings.changed` |
| `GET /admin/network`, `PUT /admin/network` | Allowed outgoing destinations (`NFR-SEC-022`) | `egress.allow_list_changed` |
| `GET /admin/workspaces` | All workspaces with owners and usage; no access to content | — |
| `GET /admin/audit`, `POST /admin/audit/export` (202), `POST /admin/audit/verify` (202) | Search, export and verify the audit log (`FR-WS-053`) | `audit.exported`, `audit.verified` |
| `GET /admin/health` | Services, versions, queues, storage, keys, backups, isolation levels (`FR-WS-080`) | — |
| `GET /admin/licences` | Third-party notices | — |
| `POST /admin/reports/access-review` (202), `/personal-data` (202), `/evidence-pack` (202) | Reports (`NFR-SEC-040`, `FR-WS-086`) | `audit.exported` |
| `POST /admin/sessions/revoke-all` | Sign everyone out | `auth.session_revoked` |

## Sandbox listener

`/sandbox/v1`, reachable only from the sandbox network, authenticated by the sandbox token. It
offers the subset used by the Python library, with identical request and response formats:

| Operation | Maps to |
|---|---|
| `POST /sandbox/v1/query/rows`, `/semantic`, `/sql` | The query endpoints |
| `POST /sandbox/v1/connections/{name}/query` | Run SQL through a connection; credentials stay on the server (`FR-NB-045`) |
| `POST /sandbox/v1/datasets/write` | Write a dataframe as a dataset (`FR-NB-027`) |
| `GET /sandbox/v1/secrets/{name}` | Read a workspace secret (`FR-NB-046`) |
| `POST /sandbox/v1/runs`, `/runs/{id}/params`, `/metrics`, `/artifacts`, `/model`, `/heartbeat` | Experiment tracking |
| `GET /sandbox/v1/models/{name}/versions/{n}/files` | Load a model inside the sandbox (`FR-ML-087`) |
| `GET /sandbox/v1/context` | The notebook or job, its parameters, the running user's display name |
