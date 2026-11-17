# Runtime flows

Sequence diagrams for the flows that cross several services. Sandbox data access and training jobs
are in [sandbox.md](sandbox.md).

## Sign-in

Every sign-in goes through the identity server (bundled Keycloak, or the organisation's own
provider in external-only mode). DataLab never receives a password.

```mermaid
sequenceDiagram
    participant B as Browser
    participant A as API service
    participant I as Identity server (Keycloak)
    B->>A: GET /api/v1/auth/start
    A-->>B: redirect to identity server (state, nonce, PKCE challenge)
    B->>I: password and one-time code,<br/>or company single sign-on
    I-->>B: redirect back with code
    B->>A: GET /api/v1/auth/callback?code&state
    A->>I: exchange code (PKCE verifier)
    I-->>A: ID token
    A->>A: verify signature, nonce, audience,<br/>create or update user and groups,<br/>create session, audit
    A-->>B: session cookie (HttpOnly, Secure, SameSite=Lax) + CSRF token
```

## Dashboard visual with row-level security

```mermaid
sequenceDiagram
    participant B as Browser
    participant A as API service
    participant Q as Query service
    participant C as Result cache
    participant D as DuckDB
    B->>A: POST /api/v1/query/semantic (model, fields, measures, filters)
    A->>A: session → user, check view permission on dashboard and model,<br/>build security context, audit "read data"
    A->>Q: semantic query + security context
    Q->>Q: plan, compile measures, security rewrite
    Q->>C: lookup (secured plan hash + dataset versions)
    alt hit
        C-->>Q: result
    else miss
        Q->>D: SQL
        D-->>Q: Arrow batches
        Q->>C: store
    end
    Q-->>A: Arrow result
    A-->>B: Arrow result
    B->>B: render with chart renderer
```

All visuals of a page are requested in one batched call; results stream back as each completes.

## Editing a recipe step and seeing the preview

```mermaid
sequenceDiagram
    participant B as Browser (recipe editor)
    participant S as Sync service
    participant A as API service
    participant Q as Query service
    B->>B: user edits form → step params change in the local document
    B->>S: CRDT update
    S->>S: validate, persist
    S-->>B: acknowledged
    Note over B: after 400 ms without edits
    B->>A: POST /api/v1/recipes/{id}/preview (draft state vector, step id, sample mode)
    A->>S: ensure draft at that state is persisted
    A->>Q: rows query on the draft recipe up to the step
    Q->>Q: build plan from steps, pushdown or sample, execute
    Q-->>A: rows + column profiles, or step error
    A-->>B: Arrow rows, profiles, per-step status
    B->>B: update preview and step status icons
```

Other editors of the same recipe receive the update through the sync service and request their own
preview; identical previews are served from the result cache.

## Publishing a recipe and refreshing

```mermaid
sequenceDiagram
    participant B as Browser
    participant A as API service
    participant W as Worker
    participant Q as Query service
    participant F as File storage
    B->>A: POST /api/v1/documents/{id}/publish
    A->>A: materialise and validate, new published version,<br/>update lineage, enqueue refresh job, audit
    A-->>B: job id
    W->>Q: build extract (dataset, recipe version, run-as security context)
    Q->>F: write Parquet to new version directory
    Q->>Q: compute statistics, run quality assertions
    alt success
        Q-->>W: version ready
        W->>A: switch current version (one transaction), enqueue dependents
        A-->>B: notification: refresh succeeded
    else failure
        Q-->>W: error
        W->>A: job failed (retry or notify), previous version stays current
    end
```

## Running a notebook cell

```mermaid
sequenceDiagram
    participant B as Browser A (runs)
    participant B2 as Browser B (watching)
    participant A as API service · notebook gateway
    participant L as Launcher
    participant K as Kernel sandbox
    participant S as Sync service
    B->>A: execute(cell id, source) over /kernels WebSocket
    A->>A: check run-code permission, audit
    opt no kernel session
        A->>L: create(kernel, environment, resources, token)
        L->>K: start
        K->>A: agent connects
    end
    A->>K: set active token (user A), execute_request
    K-->>A: status busy, stream, display_data, execute_reply
    A-->>B: kernel messages (sanitised)
    A-->>B2: kernel messages (sanitised)
    A->>A: store outputs in file storage
    A->>S: write output reference, count, duration, runner into the cell
    S-->>B: CRDT update
    S-->>B2: CRDT update
```

## Simultaneous editing of a dashboard

```mermaid
sequenceDiagram
    participant A1 as Browser A
    participant S as Sync service
    participant P as PostgreSQL
    participant B1 as Browser B
    A1->>S: connect (document token)
    B1->>S: connect (document token)
    S-->>A1: sync step: missing updates
    S-->>B1: sync step: missing updates
    A1->>S: update (move visual V)
    S->>S: validate against dashboard schema
    S->>P: append DOC_UPDATE
    S-->>A1: ack
    S-->>B1: update (move visual V)
    A1->>S: awareness (selection: V)
    S-->>B1: awareness (A selects V)
    Note over A1,B1: concurrent edits to the same property converge to the last writer
```

## Batch prediction

```mermaid
sequenceDiagram
    participant W as Worker
    participant L as Launcher
    participant T as Task sandbox
    participant A as API service
    participant Q as Query service
    W->>L: create(task, model's environment, resources, token of job owner)
    L->>T: start
    T->>A: fetch model version files
    T->>A: read input dataset in batches (data access API)
    A->>Q: rows query + security context of job owner
    Q-->>A: Arrow batches
    A-->>T: Arrow batches
    T->>T: apply fitted pipeline and model
    T->>A: write predictions as Arrow stream
    A->>Q: write new extract version of output dataset
    W->>A: job succeeded, switch version, lineage, audit
```
