# Real-time channels

Three channels carry live traffic. All are internal contracts: browser and server are released
together ([README.md](README.md#stability)).

| Channel | Transport | Carries | Authentication |
|---|---|---|---|
| Document sync | WebSocket `/sync/v1/{document_id}` | Document edits and presence | Document token |
| Kernel | WebSocket `/kernels/v1/{notebook_id}` | Code execution and kernel messages | Kernel token |
| Server events | Server-sent events `GET /api/v1/events` | Notifications and status changes | Session |

Common rules for the two WebSockets:

- The `Origin` header must be the application's, `https://<DL_HOSTNAME>`: the sync service refuses
  the upgrade with 403 otherwise (no `Origin` included), and the gateway checks it too.
- The token is sent in the first message, never in the address. The server closes the connection
  if no valid `auth` arrives within 5 seconds.
- Tokens last 5 minutes; the client sends a fresh one with `refresh` before expiry. A connection
  whose token expires is closed with code 4401.
- Text frames are JSON control messages `{ "type": "…", … }`; binary frames are defined per channel.
- Heartbeat: protocol-level ping every 20 seconds; a side silent for 45 seconds is disconnected (the
  service closes with 1001; any frame, a pong included, is a sign of life).
- Close codes: 4400 malformed, 4401 unauthenticated or expired, 4403 permission lost, 4404
  unknown document, 4409 schema violation (resynchronise), 4413 message too large, 4429 rate
  limit, 4500 server fault. The close reason is a short fixed phrase, never a value of the
  document or the token.

## Document sync

Design in [collaboration.md](../02-architecture/collaboration.md).

### Session

```mermaid
sequenceDiagram
    participant C as Browser
    participant A as API service
    participant S as Sync service
    C->>A: POST /api/v1/documents/{id}/token
    A-->>C: token (user, document, read or write, 5 min)
    C->>S: open WebSocket /sync/v1/{id}
    C->>S: auth (token, client schema)
    S-->>C: ready (schema version, access, server time)
    C->>S: binary: sync step 1 (state vector)
    S-->>C: binary: sync step 2 (missing updates)
    S-->>C: binary: sync step 1
    C->>S: binary: sync step 2 (offline edits)
    loop while open
        C->>S: binary: update
        S-->>C: ack (sequence number)
        S-->>C: binary: updates of others, awareness
    end
```

### Binary frames

```
frame   = channel (varuint) , kind (varuint) , payload
kind 0  = sync        payload: a Yjs sync protocol message (step 1, step 2 or update)
kind 1  = awareness   payload: a Yjs awareness protocol message
```

`channel` 0 is the document root, the only channel the sync service serves in M1. Sheets load
their cell blocks as separate sub-documents on demand; each open block is given a channel number.
The messages below, and the storage of block states, come with the sheet editor's sync work (M4,
#158 decision 9): until then a frame on another channel, and an `open_block`, close the connection
with 4400.

A sync message is `varuint(0 step 1 | 1 step 2 | 2 update)` then the payload as a length-prefixed
byte string; an awareness message is the Yjs awareness update as a length-prefixed byte string
(`varuint(count)`, then per client `varuint(client id)`, `varuint(clock)`, the JSON state as a
length-prefixed string). A frame with bytes after its message is malformed (4400).

| Control message | Direction | Meaning |
|---|---|---|
| `{type: "open_block", block: "tab1/12", channel: 7}` | client → server | Start synchronising a block on a channel |
| `{type: "close_block", channel: 7}` | client → server | Stop |
| `{type: "block_ready", channel: 7}` | server → client | The block is loaded |

### Control messages

| Message | Direction | Meaning |
|---|---|---|
| `auth {token, client_schema}` | → server | First message. `client_schema` is the document schema version the client's build knows (optional); anything else than a text message of this shape closes with 4400 |
| `ready {schema_version, access, server_time}` | → client | `access` is `write` or `read` (read-only connections receive updates and may send awareness only); `server_time` is seconds since the epoch |
| `refresh {token}` | → server | New token before expiry. It must carry the same user, document and access as the connection, otherwise the connection closes with 4403; an invalid one closes with 4401. A refused refresh is audited like a refused `auth` |
| `ack {seq}` | → client | The update is persisted (`NFR-REL-001`); `seq` is the `doc_update.seq` of its row; the editor's "saved" indicator follows it. An update that changes nothing because the document already has it (a resend after reconnection) is acknowledged with the document's latest `seq` and not stored again. A read connection's step 2 that changes nothing (Yjs's step 2 carries the delete set the client already shares) is accepted, neither stored, relayed nor acknowledged |
| `reject {reason, path}` | → client | The update broke the document schema (`reason` is the stable code of the rule, `path` the node, as `datalab_core` reports them) or a size limit (`too_large`, empty path). The connection then closes with 4409, or 4413 for `too_large`; the client must discard local state and resynchronise. The update is neither stored nor broadcast |
| `revoked {reason}` | → client | Permission changed (`permission_lost`); the connection closes with 4403 within 5 seconds of the change |
| `version {number, kind, author_id}` | → client | The sync service cut a version (`kind` is `automatic`; `author_id` is the user of the last update it covers, or null once that user is deleted). Sent to every connection of the document. A restore or a discard first records the draft as an `automatic` version, then the restored one (`author_id` is the user who asked). A named version and a publication, which the API service records, are announced by the sync service the same way, with `kind` `named` and `author_id` the user who made them, when the API service has left it a notice (WP-M1-41, #172 decision 10); viewers and editors watching the document also receive `document.published` |
| `migrate {schema_version}` | → client | Sent after `ready` when the document's schema version is newer than `client_schema`; the client must reload if its build is older |

### Presence

The awareness state of each client is a small JSON object, validated and size-limited by the
server:

```json
{
  "user": { "id": "…", "name": "Amina", "color": "presence-3" },
  "selection": { "kind": "cell", "tab": "t_1", "range": "B4:C9" },
  "editing": { "element": "c_7ha2p0", "field": "source" },
  "view": { "tab": "t_1" }
}
```

`selection.kind` is `cell`, `visual`, `step`, `notebook_cell`, `measure` or `relationship`
(`FR-COLLAB-004`). The `user` part is set by the server from the token: a client cannot present
itself as someone else (#158, decision 10):

- The server replaces `user` with `{"id": <token subject>, "color": "presence-<n>"}`; `<n>` is 1
  to 8, from a stable hash of the user id. It carries no `name`: the browser resolves names from
  the directory.
- A state is a JSON object of at most 4 KiB, with only the keys `user`, `selection`, `editing` and
  `view`, the last three being objects, and `selection.kind` one of the kinds above. A larger
  state closes with 4413; any other malformed state closes with 4400. `null` removes the client's
  state.
- A read connection may send awareness. A connection may use at most 8 Yjs client ids, and an id
  belongs to the connection that first sent it (another connection using it closes with 4400). A
  state with a clock not above the one held is ignored.
- A client that joins receives the states present, in one awareness message; a client that leaves
  has its states removed for the others (clock + 1, state `null`).

### Limits

| Limit | Value | When exceeded |
|---|---|---|
| One message | 1 MB (text control messages: 64 KiB) | Close 4413 |
| Frames per second per client | 60, bursts of 200 (a token bucket; every frame counts, a ping or pong included) | Close 4429; other clients are not affected |
| Clients per document | 50 | The 51st is refused with 4429 |
| Document size (compacted) | 100 MB for a sheet across blocks; 20 MB for other kinds | `reject {reason: "too_large", path: ""}`, then close 4413; the update is not stored |
| Awareness state | 4 KiB | Close 4413 |

### Enforcement during a connection

- **Order and storage.** Each loaded document has one writer, a single task: its updates are
  validated, appended to `doc_update` and compacted one at a time (#160, N2). An update is
  acknowledged and relayed only after its row is stored. If the store fails, the document is
  unloaded, every client of it is closed with 4500, and the next connection loads what is stored.
- **Read connections.** An update from a read connection that changes the document's state closes
  with 4403 (the state is not kept); one that changes nothing is ignored.
- **Slow readers.** A client that does not read is never waited for: when its queue of frames
  (256) is full the connection closes with 4500, and a write to a socket that takes longer than the
  45 seconds of silence ends the connection. Its session ends with it, and the document unloads
  when it was the last client. A client resynchronises when it reconnects.
- **Expiry.** The connection closes with 4401 at or before the second the token expires, never
  after.
- **Compaction.** In one transaction the service writes `snapshot` (the encoded state) and
  `snapshot_seq` (the last folded `seq`) and deletes the updates up to it. It runs after 500
  stored updates, 60 seconds after the first uncompacted update, and when the last client leaves;
  a failed compaction leaves everything stored and is tried again 60 seconds later. A document
  unloads after the last client leaves.
- **Sessions and revocation.** Each connection is a `doc_session` row while it lives; the
  service removes the rows of an earlier run when it starts. A notification of
  `datalab_sync_revoke` for a session sends `revoked` and closes it with 4403.
- **Refused tokens.** A refused `auth` or `refresh` is written to `audit_inbox` with its reason
  (`malformed`, `key`, `signature`, `audience`, `issuer`, `expired`, `document`, `permission`),
  the document and, when the signature was good, the user. At most 20 rows a second are written,
  with a burst of 100: the answer to the client never depends on it.
- **Keys.** The public keys are read from `token_key` at start, and again every 60 seconds at most: a
  key added by a rotation is found within a minute.
- **Refusals by close code.** `auth` missing after 5 seconds: 4401. Not an `auth` message: 4400.
  Invalid, expired, or wrong audience or issuer: 4401. A token for another document: 4403.
  Unknown document: 4404. A document that cannot be loaded (a kind this build does not serve, a
  damaged state, a store that does not answer): 4500.

## Kernel channel

One shared kernel per notebook (`FR-COLLAB-007`). Messages are JSON; they mirror the Jupyter
messaging protocol in a reduced, validated form
([ADR-0011](../02-architecture/adr/0011-jupyter-kernel-protocol.md)). The gateway never forwards a
raw kernel message.

### Client → server

| Message | Meaning |
|---|---|
| `auth {token}`, `refresh {token}` | As above |
| `execute {request_id, cell_id, source, source_hash}` | Run a cell. The source is sent, not read from the document, so what runs is exactly what the user saw; the gateway records it with the output |
| `execute_many {request_id, cells: [{cell_id, source, source_hash}], stop_on_error}` | Run several cells in order (`FR-NB-003`) |
| `interrupt {}` | Interrupt the running cell |
| `clear_queue {}` | Remove queued cells |
| `complete {request_id, cell_id, source, cursor}` | Completion (`FR-NB-011`) |
| `inspect {request_id, cell_id, source, cursor}` | Documentation on hover, signature help |
| `variables {request_id}` | List of variables (`FR-NB-010`) |
| `input_reply {request_id, value}` | Answer to an input request |
| `widget {comm_id, data}` | Message to an interactive output |

### Server → client

Broadcast to every editor attached to the notebook, unless marked *requester only*.

| Message | Meaning |
|---|---|
| `ready {kernel: {status, environment_id, resources, started_at}, queue: […]}` | After `auth` |
| `kernel_status {status}` | `starting`, `idle`, `busy`, `restarting`, `dead`, `stopped` |
| `queue {items: [{request_id, cell_id, user_id}]}` | Current execution queue |
| `execute_start {request_id, cell_id, user_id, execution_count}` | A cell starts; `user_id` is the runner |
| `stream {cell_id, name, text}` | `stdout` or `stderr` text, coalesced |
| `output {cell_id, output_id, mime, data \| ref, metadata}` | A rich output. Small outputs are inline; large ones are a reference fetched from the API. HTML is already sanitised |
| `dataframe {cell_id, output_id, columns, row_count}` | A dataframe output: only its description; rows are fetched with a rows query (`FR-NB-007`) |
| `clear_output {cell_id, wait}` | |
| `error {cell_id, name, message, traceback}` | Traceback with internal paths removed |
| `execute_done {request_id, cell_id, status, duration_ms}` | `ok`, `error` or `aborted`. The gateway then writes the output references into the document through the sync service |
| `input_request {request_id, prompt, password}` | *Runner only* |
| `complete_reply`, `inspect_reply`, `variables_reply` | *Requester only* |
| `widget {comm_id, data}` | |
| `notice {code, message}` | For example `different_data_access`: editors of this notebook have different access to a loaded dataset ([threat-model.md](../04-security/threat-model.md), `T-SBX-05`) |

### Rules

- A user needs edit permission and `code.run` to obtain a kernel token; viewers of a published
  notebook see stored outputs through the API and never connect.
- Before each execution the gateway sets the sandbox's active token to the runner's
  ([sandbox.md](../02-architecture/sandbox.md)).
- Output limits: 1 MB per stream message after coalescing, 10 MB per output, 100 MB per cell;
  beyond, the output is truncated with a notice.
- If the gateway restarts, clients reconnect and receive `ready` with the current state; outputs
  produced meanwhile are replayed from the stored outputs.

## Server events

`GET /api/v1/events` with `Accept: text/event-stream`. One stream per browser tab; the client
states what it watches with query parameters (`workspace_id`, `object_id`, `job_id`, repeated).
`Last-Event-ID` resumes after a disconnection; the server keeps 5 minutes of events per user.

| Event | Data | Sent to |
|---|---|---|
| `notification` | `{id, kind, title, object_id, created_at}` | The user (`FR-COLLAB-009`, `FR-WS-064`) |
| `job.updated` | `{id, type, status, progress, stage}` | The job's owner and watchers |
| `run.metric` | `{run_id, key, step, value}` batched every second | Watchers of the run (live training curves) |
| `run.updated` | `{run_id, status}` | Watchers of the experiment |
| `dataset.version` | `{dataset_id, version}` | Watchers of the dataset and of documents that use it: open dashboards and sheets re-query |
| `document.published` | `{document_id, version}` | Viewers of the document (`FR-COLLAB-010`) |
| `comment.changed` | `{object_id, thread_id}` | Watchers of the object |
| `object.changed` | `{object_id, change}` | Watchers of the folder: rename, move, delete |
| `permission.changed` | `{object_id}` | The affected user: the interface reloads what it may show |
| `session.ended` | `{reason}` | The user: sign-out, revocation, deactivation |
| `system` | `{kind: "maintenance" \| "upgrade", at}` | Everyone |

Events carry identifiers and status only, never data values. Every event is filtered by the
recipient's permissions at send time.

### Delivery (#86)

- **Publishing.** A module that changes something publishes its event after its transaction
  commits, through `datalab_common.events`. A failure to publish is logged and does not undo the
  change; the next read shows the truth. Each event names its **audiences**, each with the
  identifiers it is delivered to and the check made before sending:

  | Audience | Delivered to | Checked at send time |
  |---|---|---|
  | Users | The tabs of the listed users | Nothing more |
  | Sessions | The tabs of the listed sessions | Nothing more |
  | Watchers | Tabs watching one of the listed identifiers | `view` on the audience's check target, through `authz` |
  | Everyone | Every tab | Nothing more |

- **One stream for the deployment.** Events go to one Valkey stream holding 5 minutes of
  events. Each tab reads it from its own position and keeps what is for it. The event id is the
  stream entry id, so `Last-Event-ID` resumes after the last event the browser received, once
  each and in order. An id older than the retention, malformed, or given after Valkey lost the
  stream starts afresh with a `system` event `{kind: "resync"}`, and the interface reloads what
  it shows. Losing Valkey loses only live updates.
- **Watching.** `workspace_id` watches the workspace and its root folder; `object_id` watches an
  object or a folder; `job_id` a job.
- **The check follows the place of the change.** A change visible where it happened is checked
  there:
  - a renamed or restored object or folder: `view` on that object or folder;
  - a deletion: `view` on the folder or workspace it was in;
  - a move: `view` on the old place for the watchers of the old place, and `view` on the moved
    object or folder for the watchers of the new one.

  Watchers of the old place receive a move or a deletion: they could view the object just
  before, and nothing else is told. When a restriction below the role (`FR-WS-038`) exists, its
  work package revisits the deletion's check.
- **Limits.** At most 5 open streams per user (a 6th answers 429 `too_many_streams`). At most 50
  watched identifiers per stream (more answers 400). A comment line is sent every 20 seconds to
  keep the connection open. A stream closes after 30 minutes, and the browser reconnects with
  `Last-Event-ID`, so that no proxy timeout cuts it unseen. The open streams are counted in Valkey, each entry expiring
  60 seconds after its last keep-alive; while Valkey does not answer, the limit is relaxed.
- **Session.** The session is checked at each keep-alive. A session that has ended receives
  `session.ended` and its stream closes. Sign-out, revocation and deactivation also publish
  `session.ended`, so that it arrives at once: sign-out and revocation to the tabs of that
  session, deactivation to all the user's tabs. Its `reason` is `signed_out`, `revoked`,
  `deactivated` or `expired`.
- **Valkey not answering.** The stream is opened and kept alive. The server tries Valkey again
  every 5 seconds, and when it answers sends `resync`, as events published meanwhile are lost.
- **Refusals.** Without a session: 401. With a personal token: 403 `permission_denied`, as the
  other session-only endpoints. Watching an identifier the user may not view is not an error;
  that identifier simply sends nothing.
