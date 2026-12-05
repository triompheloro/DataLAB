# Data model

DataLab stores three kinds of data in three places:

| Kind | Where | Examples |
|---|---|---|
| Metadata and documents | PostgreSQL | Users, permissions, object catalogue, document content, jobs, runs, audit |
| Bulk data | File storage (mounted volume) | Extracts (Parquet), uploads, model files, checkpoints, notebook outputs, exports |
| Disposable data | Valkey | Query result cache, rate limit counters, presence, server events (one stream, 5 minutes) |

Passwords and two-factor secrets are not in this schema: they live in the bundled identity server
(Keycloak), which has its own database in the same PostgreSQL instance
([ADR-0013](adr/0013-authentication.md)). DataLab keeps a `USER` row per person for permissions,
ownership and audit, linked by the token subject.

Losing Valkey loses nothing. Backups cover PostgreSQL, file storage and the encryption key
([deployment.md](deployment.md)).

## Metadata schema — identity and access

```mermaid
erDiagram
    USER ||--o{ GROUP_MEMBER : "belongs to"
    GROUP ||--o{ GROUP_MEMBER : has
    USER ||--o{ SESSION : has
    SESSION ||--o{ SIGN_IN_REQUEST : "re-authenticated by"
    USER ||--o{ API_TOKEN : owns
    USER ||--o{ USER_ATTRIBUTE : has
    WORKSPACE ||--o{ WORKSPACE_MEMBER : has
    WORKSPACE ||--o{ FOLDER : contains
    FOLDER ||--o{ FOLDER : contains
    FOLDER ||--o{ OBJECT : contains
    OBJECT ||--o{ PERMISSION : "granted by"
    OBJECT ||--o{ OBJECT_VISIT : "visited in"
    OBJECT ||--o{ FAVOURITE : "favourite of"
    FOLDER ||--o{ PERMISSION : "granted by"
    WORKSPACE ||--o{ WORKSPACE_PERMISSION : sets
    WORKSPACE ||--o{ SECRET : holds
    WORKSPACE ||--o{ ENCRYPTION_KEY : "encrypted with"

    USER {
        uuid id PK
        text email UK
        text display_name
        text subject UK "identity server subject"
        text origin "local | federated"
        text status "active | deactivated"
        bool is_platform_admin
        timestamptz last_sign_in
        jsonb preferences "language, regional format, theme, density"
    }
    GROUP {
        uuid id PK
        text name
        text origin "local | federated"
    }
    GROUP_MEMBER {
        uuid group_id PK,FK
        uuid user_id PK,FK
    }
    USER_ATTRIBUTE {
        uuid user_id PK,FK
        text name PK
        text value
        text source "administrator | identity_provider"
    }
    SIGN_IN_REQUEST {
        bytea state_hash PK "SHA-256 of the state"
        text nonce
        text code_verifier "PKCE"
        text return_to "same-origin path"
        uuid reauthenticated_session_id FK "re-authentication of this session"
        timestamptz created_at
        timestamptz expires_at "10 minutes"
    }
    RATE_LIMIT_COUNTER {
        text name PK "limit, key and minute"
        int count
        timestamptz expires_at "two minutes; sign-in limits while Valkey does not answer"
    }
    SESSION {
        uuid id PK
        uuid user_id FK
        bytea token_hash UK "SHA-256 of the identifier"
        text idp_session_id "identity server session, for back-channel logout"
        text auth_method "local | federated"
        bool two_factor
        timestamptz authenticated_at "last sign-in or re-authentication"
        inet address "at creation"
        text user_agent "at creation"
        timestamptz created_at
        timestamptz last_activity_at
        timestamptz expires_at "maximum lifetime"
        timestamptz revoked_at
        bytea id_token "sealed; for sign-out, removed at revocation"
    }
    API_TOKEN {
        uuid id PK
        uuid user_id FK
        text name
        bytea token_hash UK "SHA-256 of the token"
        text[] scopes "read | write | run | admin"
        uuid workspace_id FK "optional binding"
        cidr allowed_range "optional binding"
        timestamptz created_at
        timestamptz expires_at "at most 1 year"
        timestamptz last_used_at
        timestamptz revoked_at
    }
    WORKSPACE {
        uuid id PK
        text name
        bool is_personal
        jsonb quotas
        text description
        int version "grows with every change; the ETag"
    }
    IDEMPOTENCY_KEY {
        uuid user_id PK,FK
        text key PK "the Idempotency-Key header"
        text request_digest "method, path and body of the first use"
        int status "null while the first request runs"
        jsonb body "the first answer; never a secret"
        jsonb headers
        timestamptz expires_at "24 hours"
    }
    PLATFORM_SETTING {
        text name PK "workspace_creation, …"
        jsonb value
        timestamptz updated_at
    }
    WORKSPACE_MEMBER {
        uuid workspace_id PK,FK
        uuid principal_id PK "user or group"
        text principal_type "user | group"
        text role "administrator | editor | viewer"
    }
    FOLDER {
        uuid id PK
        uuid workspace_id FK
        uuid parent_id FK "null at the workspace root"
        text name
        timestamptz deleted_at "recycle bin"
        int version "ETag, grows with every change (#63)"
    }
    OBJECT {
        uuid id PK
        uuid workspace_id FK
        uuid folder_id FK
        text type "connection | dataset | data_model | sheet | dashboard | notebook | experiment | registered_model"
        text name
        text description
        uuid owner_id FK
        text[] tags
        timestamptz deleted_at "recycle bin"
        tsvector search
        int version "ETag, grows with every change (#63)"
        timestamptz created_at
        timestamptz updated_at
    }
    OBJECT_VISIT {
        uuid user_id PK,FK
        uuid object_id PK,FK
        timestamptz visited_at "last visit: /me/recent"
    }
    FAVOURITE {
        uuid user_id PK,FK
        uuid object_id PK,FK
        timestamptz created_at
    }
    PERMISSION {
        uuid id PK
        uuid workspace_id FK
        uuid target_id "object or folder"
        text target_type "object | folder"
        uuid principal_id
        text principal_type "user | group"
        text level "view | edit | manage"
    }
    WORKSPACE_PERMISSION {
        uuid id PK
        uuid workspace_id FK
        text principal_type "role | user | group"
        text role "administrator | editor | viewer, when principal_type is role"
        uuid principal_id "user or group, otherwise"
        text capability "authorization.md, Capabilities"
        uuid scope_id "connection or dataset id when relevant"
        bool allowed
    }
    SECRET {
        uuid id PK
        uuid workspace_id FK
        text name
        bytea value_enc
        timestamptz created_at
        timestamptz updated_at
    }
    ENCRYPTION_KEY {
        uuid key_id PK "one per scope"
        int version PK
        uuid workspace_id FK "null for the platform key"
        text master_key_id "the master key that wraps it"
        bytea wrapped "the data key, wrapped (secrets-and-crypto.md)"
        timestamptz created_at
        timestamptz retired_at "set when a newer version replaces it"
    }
```

Keys and constraints of these tables, beyond the diagram:

- `USER.email` is unique compared case-insensitively ([authentication.md](../04-security/authentication.md)).
- `GROUP.name` is unique per `origin`, so a local group and a group of the identity provider may share a
  name. `SECRET.name` is unique per workspace.
- A folder's parent and an object's folder are in the same workspace as the folder or object itself
  (composite foreign keys on `workspace_id`).
- `FOLDER` names are unique among the folders of one parent; `OBJECT` names are not, since an object is
  found by id.
- `PERMISSION` has one row per target and principal; `target_id` has no foreign key because it names a
  folder or an object, as `target_type` says.
- `WORKSPACE_PERMISSION` has one row per workspace, principal, capability and scope.
- A text column listing values in the diagram accepts only those values.
- The CSRF token is not stored: how it is bound to the session is decided with sign-in (WP-M1-07).
- Grants on a folder or object are deleted with it when it is purged from the recycle bin.
- `ENCRYPTION_KEY` holds the platform key and each workspace's key, only wrapped by the master
  key; a workspace's keys are deleted with it, so its secrets become unrecoverable. There is one
  row per scope and version.
- Row-level security policies on the tables that carry `workspace_id` are created with the security
  context (WP-M1-11), which sets the workspaces of the current request.

`OBJECT` is the common catalogue row for everything shown in the workspace browser. Each type has
its own table keyed by the same `id` (below). Search, permissions, lineage, favourites, comments
and the recycle bin all work on `OBJECT`, so they are implemented once.

## Metadata schema — data and documents

```mermaid
erDiagram
    OBJECT ||--o| CONNECTION : is
    OBJECT ||--o| DATASET : is
    OBJECT ||--o| DOCUMENT : is
    DATASET ||--o{ DATASET_COLUMN : has
    DATASET ||--o{ DATASET_VERSION : has
    DATASET ||--o{ RLS_RULE : "restricted by"
    DATASET }o--o| CONNECTION : "reads from"
    DOCUMENT ||--o{ DOC_UPDATE : "edited by"
    DOCUMENT ||--o{ DOC_VERSION : has
    DOCUMENT ||--o{ DOC_COMMAND : receives
    DOCUMENT ||--o{ COMMENT_THREAD : has
    COMMENT_THREAD ||--o{ COMMENT : has
    OBJECT ||--o{ LINEAGE_EDGE : "depends on"
    UPLOAD |o--o| UPLOAD : "replaced by"

    CONNECTION {
        uuid id PK
        uuid workspace_id FK "row-level security, as for SECRET"
        text driver "the connector's type identifier: postgres, mysql, sqlserver"
        jsonb settings "host, port, database, tls (verify, ca_certificate): never a credential"
        bytea credentials_enc "user and password, sealed by the secrets envelope of the workspace"
    }
    DATASET {
        uuid id PK
        uuid recipe_doc_id FK "the recipe document"
        text storage "extract | live"
        uuid current_version_id FK
        bool rls_enabled
        bool access_through_documents
        bool derived_from_secured
        jsonb incremental "column, mode"
    }
    UPLOAD {
        uuid id PK
        uuid workspace_id FK
        uuid uploader_id FK
        text filename "the name the user gave: metadata, never a path"
        bigint size_bytes "declared at the start"
        int part_bytes "size of each part but the last"
        text state "receiving | complete | parsed"
        jsonb columns "names and types of the last parse, never a value"
        bigint row_count
        bigint parsed_bytes
        uuid replaced_by FK "the upload that took its place as a source"
        timestamptz created_at
        timestamptz updated_at
    }
    DATASET_COLUMN {
        uuid id PK
        uuid dataset_id FK
        text name
        text type
        text description
        text semantic_type
        bool sensitive
        int position
    }
    DATASET_VERSION {
        uuid id PK
        uuid dataset_id FK
        int number
        text path "directory of Parquet files"
        bigint row_count
        bigint bytes
        jsonb schema
        jsonb statistics "row count; per column distinct count, minimum, maximum, null count"
        bool pinned "a run uses it: retention keeps it"
        timestamptz created_at
        timestamptz expires_at "null while pinned or current"
    }
    RLS_RULE {
        uuid id PK
        uuid dataset_id FK
        text name
        text expression "FR-EXPR, stored in English form"
        uuid[] principals
    }
    DOCUMENT {
        uuid id PK "the id of its object"
        uuid workspace_id FK
        text kind "recipe | data_model | sheet | dashboard | notebook | experiment"
        int schema_version
        bytea snapshot "compacted CRDT state"
        bigint snapshot_seq "updates up to this number are in the snapshot"
        uuid published_version_id FK "the version viewers read; empty until the first publication"
    }
    DOC_UPDATE {
        bigint seq PK
        uuid document_id FK
        uuid workspace_id FK
        bytea update "CRDT update"
        uuid user_id FK
        timestamptz at
    }
    DOC_VERSION {
        uuid id PK
        uuid document_id FK
        uuid workspace_id FK
        int number "1, 2, 3 ... in the document's history; unique per document"
        bytea state "CRDT state at this version"
        bytea materialised "the content as the core materialises it: JSON bytes, exactly"
        bigint covered_seq "the last doc_update this version covers"
        uuid[] authors "users of the updates since the previous version"
        text kind "automatic | named"
        text name "set when the user names the version"
        bool is_published "the version was published"
        timestamptz at
    }
    DOC_COMMAND {
        uuid id PK
        uuid document_id FK
        uuid workspace_id FK
        text kind "restore | discard | announce"
        int version_number "the version to restore; the published one for a discard; the one announced"
        uuid requested_by FK "the user who asked; null once deleted"
        text status "pending | done | failed"
        bigint applied_seq "the doc_update that holds the change, once stored"
        int result_version "the number of the version the command made"
        text reason "why it failed: a stable code"
        timestamptz created_at
        timestamptz handled_at
    }
    LINEAGE_EDGE {
        uuid from_id "upstream object, or source"
        uuid to_id "downstream object"
        text kind "reads | uses | produces"
    }
```

- A **document** is the editable content of a recipe, data model, sheet, dashboard, notebook or
  experiment setup. Its live state is a CRDT ([collaboration.md](collaboration.md)); services read
  the `materialised` JSON of a version, never the CRDT bytes.
- `DOCUMENT.kind` is any kind `datalab_core.kinds()` lists (`FR-COLLAB-003`); the column has no
  list of its own, because the build that serves the documents knows its kinds (#158, decision 8).
  A kind's catalogue object type is the kind's own name, except for the test-only `scratch`, which
  is a `sheet`. `DOCUMENT.published_version_id` joins the table with `DOC_VERSION`
  (WP-M1-40).
- A **version** is immutable: the services' role and the sync service's role may read and insert
  `DOC_VERSION` rows, never change or delete them. The sync service cuts the `automatic` ones
  (#172, decision 1): when changes exist since the last version and 10 minutes have passed since
  the first of them (the "10 minutes of activity" of collaboration.md) or the last editor leaves,
  and always before a compaction folds updates that no version covers, so that `authors` never
  depend on rows compaction deletes. The API service writes the `named` ones: a version the user names, and each publication, which also sets `is_published`
  and `DOCUMENT.published_version_id`. `number` is the next one of the document; two writers
  that race on it are told by the unique index, and the loser starts again. A publication is a
  `named` version with no name. `materialised` is bytes, not `jsonb`: the core accepts a NUL in
  text and `jsonb` does not (#172, decision 12); a service that needs structure parses it.
- A **command** is how the API service changes a draft, which only the sync service writes
  (#172, decision 2): it inserts a `DOC_COMMAND` row and `pg_notify('datalab_sync_command', id)`
  fires with the insert. The sync service handles the row in the document's single writer, loading
  the document if needed, and answers in place: `applied_seq` and `result_version` are set in the statement
  that stores the update and the restored version, so that a command handled twice (a restart
  between storing and marking) changes the draft once; then `status` is `done`, or `failed` with
  a `reason`. A
  `restore` and a `discard` (a restore to the published version, resolved by the API service when
  it inserts the row) first record the draft as an `automatic` version, so that nothing is lost,
  then replace its content with that of the version and record the result as a new version. An
  `announce` makes the sync service send the `version` frame of a named version or a publication
  (#172, decision 10) and changes nothing. The API service reads and inserts commands, the sync
  service reads them and changes only the five columns of its answer; no row is removed but
  with its document.
- A **dataset** always has a recipe document, even when the recipe is a single source step.
- `LINEAGE_EDGE` rows are rewritten each time a document is published.

## Metadata schema — document sync

How the API service and the sync service share a database and nothing else (#158, decisions 1 to
6). The sync service connects as its own role, `datalab_sync`, and holds no private key.

```mermaid
erDiagram
    DOCUMENT ||--o{ DOC_SESSION : "open on"

    DOC_SESSION {
        uuid id PK
        uuid document_id "no foreign key"
        uuid user_id "no foreign key"
        text access "read | write"
        timestamptz opened_at
    }
    TOKEN_KEY {
        text kid PK "a digest of the public key"
        bytea public_key "32 bytes, Ed25519"
        timestamptz created_at
    }
    AUDIT_INBOX {
        uuid id PK
        text event "document.token_refused"
        jsonb details "reason, document and user ids; no token, no data value"
        timestamptz at
    }
```

- `DOC_SESSION` is written by the sync service for each authenticated connection; it deletes the
  row when the connection closes, and all its rows when it starts. The rows have no foreign key,
  so that a session whose document or user is gone is still found and closed.
- `TOKEN_KEY` holds the public keys the API service accepts for document tokens. It writes them at
  start and after `datalab rotate-key signing`, and deletes the ones it no longer accepts.
- `AUDIT_INBOX` holds the refusals of `auth` and `refresh` the sync service reports; the API
  service moves each into the audit chain as `document.token_refused` within 5 seconds and deletes
  the row.
- `DOCUMENT` and `DOC_UPDATE` are in the `workspace_scope` policy for the services' role. The
  sync service's role has a policy that reaches every row: the token authorises each connection.
- The sync service's role has `SELECT` on `DOCUMENT`; `UPDATE` of `snapshot`, `snapshot_seq` and
  `schema_version` on `DOCUMENT`; `SELECT` and `INSERT` on `DOC_VERSION`; `SELECT` on `DOC_COMMAND` and `UPDATE` of its `applied_seq`, `status`, `result_version`, `reason` and `handled_at`; `SELECT`, `INSERT` and `DELETE` on `DOC_UPDATE` and `DOC_SESSION`;
  `SELECT` on `TOKEN_KEY`; `INSERT` on `AUDIT_INBOX`. It is a member of no other role.
- A change that can reduce someone's access runs `pg_notify('datalab_permissions', '')` in its own
  transaction: a trigger on grants, workspace members, group members, a user's status or deletion,
  an object's folder, owner, deletion or removal, and a folder's parent, deletion or removal; and a new `DOC_SESSION` row, so that a connection opened
  with a token issued before the change is rechecked at once.

## Metadata schema — jobs, machine learning, audit

```mermaid
erDiagram
    OBJECT ||--o{ SCHEDULE : has
    SCHEDULE ||--o{ JOB : fires
    JOB ||--o{ JOB : "triggers"
    OBJECT ||--o| EXPERIMENT : is
    EXPERIMENT ||--o{ RUN : has
    RUN ||--o{ RUN_METRIC : logs
    RUN ||--o{ RUN_ARTIFACT : stores
    RUN }o--|| DATASET_VERSION : "trained on"
    RUN }o--|| ENVIRONMENT : "ran in"
    OBJECT ||--o| REGISTERED_MODEL : is
    REGISTERED_MODEL ||--o{ MODEL_VERSION : has
    MODEL_VERSION }o--|| RUN : "comes from"
    KERNEL_SESSION }o--|| ENVIRONMENT : uses

    SCHEDULE {
        uuid id PK
        uuid object_id FK
        text action "refresh | run_notebook | predict"
        jsonb trigger "cron + tz | interval | after job"
        uuid owner_id FK
        bool enabled
        jsonb params
        jsonb notify
    }
    JOB {
        uuid id PK
        text type "refresh | notebook | training | prediction | export | environment_build"
        uuid object_id FK
        uuid run_as FK
        uuid parent_job_id FK
        text status "queued | running | succeeded | failed | stopped | cancelled"
        int attempt
        jsonb resources "cpu, memory, gpu"
        text error
        text log_path
        timestamptz queued_at
        timestamptz started_at
        timestamptz finished_at
    }
    RUN {
        uuid id PK
        uuid experiment_id FK
        int number
        uuid job_id FK
        jsonb params
        jsonb final_metrics
        text pipeline_code
        uuid dataset_version_id FK
        uuid environment_id FK
        bigint seed
        uuid parent_run_id FK "hyperparameter search"
        text model_path
    }
    RUN_METRIC {
        uuid run_id FK
        text name
        int step
        float8 value
        timestamptz at
    }
    MODEL_VERSION {
        uuid id PK
        uuid model_id FK
        int number
        uuid run_id FK
        text stage "none | staging | production | archived"
        jsonb input_schema
        jsonb output_schema
        text path
        text format
    }
    ENVIRONMENT {
        uuid id PK
        text name
        jsonb packages
        text image_ref
        text status
    }
    KERNEL_SESSION {
        uuid id PK
        uuid notebook_id FK
        uuid environment_id FK
        text sandbox_id
        text status
        timestamptz last_activity
    }
    AUDIT_EVENT {
        bigint seq PK
        timestamptz time
        uuid actor_id
        text actor_type "user | system | scheduler | operator"
        uuid on_behalf_of
        text auth "session | api_token | sandbox_token | service"
        uuid auth_token_id "the token, when auth is api_token"
        inet source_addr
        text event
        text object_type
        uuid object_id
        uuid workspace_id
        text outcome "success | denied | error"
        text correlation_id
        jsonb details "never data values or secrets"
        bytea prev_hash
        bytea hash
    }
    AUDIT_CHECKPOINT {
        bigint seq PK "the last entry it covers"
        bytea hash "that entry's hash"
        timestamptz time
        text key_id "which audit checkpoint key"
        bytea mac "HMAC-SHA-256 with that key"
    }
```

- `AUDIT_EVENT` is append-only. The application's database role has `INSERT` and `SELECT` on it and
  nothing else. Each row stores the hash of the previous row and its own hash, so removal or
  alteration is detectable (`FR-WS-052`). Retention (WP-M7-07) partitions it by month; until then
  it is one table. `AUDIT_CHECKPOINT` is append-only in the same way.
- `RUN_METRIC` is partitioned by experiment; per-step metrics of large runs are down-sampled for
  display, never on write.

## Conventions for the schema

- Primary keys are UUIDv7 (time-ordered) except sequences that need a strict order (`DOC_UPDATE`,
  `AUDIT_EVENT`).
- All timestamps are `timestamptz` in UTC.
- Every table that belongs to a workspace carries `workspace_id`, and PostgreSQL row-level security
  policies restrict the application role to the workspaces of the current request as a second
  line of defence behind the authorisation component. The policy `workspace_scope` (migration
  `0007`; `0011` for `DOCUMENT` and `DOC_UPDATE`) covers `FOLDER`, `OBJECT`, `PERMISSION`,
  `WORKSPACE_PERMISSION`, `SECRET`, `DOCUMENT` and `DOC_UPDATE`, for reads and writes: a row is reached when its `workspace_id` is in the transaction setting
  `datalab.workspaces`, set by `authz` from the security context (the workspaces of the caller's
  roles, grants and owned objects, narrowed to a token's workspace), or when `authz` reads across workspaces for
  itself (`datalab.all_workspaces = on`, while it builds a context). With neither, no row.
  `WORKSPACE` and `WORKSPACE_MEMBER` define the scope and are not covered; `API_TOKEN` belongs to a
  user. Both settings are transaction-local (#49, decisions 12 and 13).
- Encrypted columns end in `_enc` and use envelope encryption (see the security phase).
- Two database roles ([application-security.md](../04-security/application-security.md), `T-API-05`):
  the migration role owns the schema and is used only to apply migrations; the services connect as a
  role that belongs to the `NOLOGIN` role `datalab_app`, to which each migration grants only the
  statements its tables allow (no `CREATE`, `DROP` or `TRUNCATE`; no `UPDATE` or `DELETE` on audit rows).
- Schema changes are Alembic migrations, forward-only ([conventions.md](../06-quality/conventions.md)), each tested against a copy of the
  previous release's schema (`NFR-REL-006`).

## File storage layout

All paths are relative to the storage root and are accessed through a storage interface with two
implementations: local directory (R1) and S3-compatible object storage (R2).

```
extracts/{dataset_id}/{version_number}/part-{n}.parquet    written once, never modified
uploads/{workspace_id}/{upload_id}/original                 the file as uploaded
uploads/{workspace_id}/{upload_id}/parsed.parquet           after isolated parsing
models/{run_id}/model/                                      model files and fitted pipeline
models/{run_id}/checkpoints/{epoch}/                        training checkpoints
artifacts/{run_id}/{name}                                   logged artefacts
outputs/{notebook_id}/{output_id}                           notebook outputs (images, large tables)
exports/{job_id}/{file}                                     generated exports, removed after 24 h
logs/{job_id}.log                                           job logs
cache/results/{hash}.arrow                                  large query results, disposable
```

- Files are immutable once written. A new extract is written to a new version directory, then
  `DATASET.current_version_id` is updated in one transaction: this is the atomic swap of
  `FR-PREP-063`.
- Old versions are deleted by a retention job after `expires_at`, unless pinned by a run
  (`FR-PREP-067`).
- Parquet files are sorted and partitioned according to the dataset's most filtered columns,
  chosen from query statistics, to allow row-group pruning.
