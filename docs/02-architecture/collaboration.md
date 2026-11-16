# Collaboration and documents

How simultaneous editing (`FR-COLLAB`), versions and publishing (`FR-VER`) work. Decision:
[ADR-0007](adr/0007-crdt-collaboration.md).

## Model

Every editable document (recipe, data model, sheet, dashboard, notebook, experiment setup) is a
**CRDT document**: a data structure that several people can change at the same time and that
always converges to the same state without a central lock. The browser uses Yjs; the sync service
uses yrs, its Rust implementation, with the same binary format.

```mermaid
flowchart LR
    subgraph b1 [Browser A]
        ea[Editor] <--> ya[Yjs document]
    end
    subgraph b2 [Browser B]
        eb[Editor] <--> yb[Yjs document]
    end
    ya <-->|WebSocket: updates, presence| sync[Sync service]
    yb <-->|WebSocket: updates, presence| sync
    sync -->|append updates, snapshots| pg[(PostgreSQL)]
    sync -->|materialise on version| api[API service]
```

## Document structure

Each document kind has a schema (crate `dl-doc`) that fixes its CRDT layout. The principle is to
give every independently editable thing its own map entry so that concurrent edits to different
things never conflict.

| Kind | Layout |
|---|---|
| Recipe | Ordered array of step ids + map `id → step` (type, params map, code text) |
| Data model | Maps of datasets, relationships, measures, calculated columns, hierarchies; diagram positions in a separate map |
| Dashboard | Ordered pages; per page, map of visuals (`id → {type, layout, roles, format}`), filters, theme |
| Notebook | Ordered array of cell ids + map `id → cell` (type, source as collaborative text, step params, output reference) |
| Sheet | Ordered tabs; per tab, cells stored in **blocks of 1,024 rows**, each block a separate sub-document loaded on demand; formats, column widths and named ranges in their own maps |
| Experiment setup | Same step structure as a recipe, plus model and training settings maps |

Rules:

- Code and text fields are collaborative text types, so two people can type in the same cell.
- Scalar properties are last-writer-wins (`FR-COLLAB-003`).
- Large or derived content is **not** in the CRDT: notebook outputs, query results, extract data,
  images. The document stores a reference; the content is in file storage.
- A document carries its `schema_version`; `dl-doc` migrates older documents on load
  (`NFR-MNT-006`).

## Sync service

| Topic | Design |
|---|---|
| Connection | WebSocket per open document. The browser first obtains a short-lived document token from the API service (which checks edit permission); the sync service verifies the token's signature and scope. |
| Protocol | The standard Yjs sync protocol (state vector exchange, then incremental updates) and awareness protocol for presence (`FR-COLLAB-004`). |
| Validation | Every incoming update is applied to a copy and checked against the document schema by `dl-doc`; an update that breaks the schema or exceeds size limits is rejected and the client is told to resynchronise. |
| Persistence | Each accepted update is appended to `DOC_UPDATE` before it is acknowledged (`NFR-REL-001`). Every N updates or M seconds the service writes a compacted snapshot and deletes the updates it covers. |
| Memory | A document is loaded on first connection and unloaded after the last client leaves. Sheet blocks load individually. |
| Permissions changing | Tokens last 5 minutes and are renewed; a revoked permission ends the session at the next renewal, or immediately through a revocation message from the API service. |
| Scaling | One instance in R1. Documents are owned by an instance; with several instances (R2), a document is routed by its id. |

## Offline and reconnection

- Updates made while disconnected are kept in the browser (IndexedDB) and sent on reconnection;
  the CRDT merge guarantees no loss on either side (`FR-COLLAB-006`).
- Actions that need the server (run, publish, query) are disabled offline.
- If the browser's stored state is older than the server's retained history allows, the client
  reloads the document and re-applies its pending local changes.

## Undo

Each client keeps an undo manager scoped to its own origin, so undo reverts only the user's own
changes (`FR-COLLAB-005`).

## Versions and publishing

```mermaid
stateDiagram-v2
    [*] --> Draft: create
    Draft --> Draft: edits (CRDT updates)
    Draft --> Draft: automatic version\n(every 10 min of activity, on close)
    Draft --> Published: publish
    Published --> UnpublishedChanges: edit
    UnpublishedChanges --> Published: publish
    UnpublishedChanges --> Published: discard changes\n(restore published version)
```

- A **version** stores the CRDT state and a **materialised** plain JSON form produced by `dl-doc`.
- **Publishing** marks a version as published and triggers, in one transaction: validation of the
  document (for example a recipe with a failing step cannot be published), update of lineage
  edges, and the kind-specific effect (recipe: enqueue a refresh; data model: new model version
  for the planner; dashboard and sheet: new content for viewers).
- **Readers never touch the CRDT.** Viewers, the query planner, the worker and the API read the
  materialised JSON of the published version (`FR-COLLAB-010`). Only editors connect to the sync
  service.
- **Restore** creates a new CRDT state equal to the old version and records it as a new version
  (`FR-VER-002`).
- **Text file format (`FR-VER-005`):** `dl-doc` converts the materialised form to and from a folder
  of text files (YAML for structure, separate files for code), specified in
  [file-format.md](../05-api/file-format.md). Import builds or updates a CRDT document from it.

## Notebooks: shared kernel

A notebook has one kernel session shared by all its editors (`FR-COLLAB-007`).

- Execution requests go to the API service's notebook gateway, not through the CRDT. The gateway
  queues them per notebook, in order, and records who asked.
- Kernel messages (status, streams, results) are broadcast to all connected editors of the notebook.
- When a cell finishes, the gateway stores its outputs in file storage and writes the output
  reference, execution count, duration and runner into the cell's entry in the CRDT, so late
  joiners see the same outputs.
- A cell's source at the moment of execution is recorded with its output; the `stale` state
  (`FR-NB-005`) is computed by comparing it with the current source and the execution order.

## Sheets: where calculation happens

- **Free-grid cells** are calculated in each browser by `dl-sheet` compiled to WebAssembly, in a
  Web Worker. The engine is deterministic, so all editors compute the same values. Only inputs
  (values and formulas) are in the CRDT, never results.
- **Volatile functions** (current date and time, random numbers) are evaluated with a seed and
  clock value stored in the document and refreshed on explicit recalculation, so editors still agree.
- **Cells that refer to datasets** send semantic queries; results are cached per security context.
  Two editors with different row-level security legitimately see different values; the cell shows
  a small indicator "depends on your data access".
- **Server-side calculation** uses the same crate natively for export, PDF, scheduled delivery and
  API access.

## Comments and notifications

Comments are ordinary rows in PostgreSQL, anchored to an element id inside the document
(`FR-COLLAB-008`). They are delivered live through the API service's notification channel (server-
sent events), not through the CRDT, so viewers of a published document can also read and write
comments where permitted.
