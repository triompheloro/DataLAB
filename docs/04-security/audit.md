# Audit log

Requirements: `FR-WS-050`…`-055`. The audit log answers "who did what, to what, when, from where,
and did it succeed" for every security-relevant action, and makes later alteration detectable.

It is distinct from service logs ([deployment.md](../02-architecture/deployment.md)), which are for
operation and are not evidence.

## Entry format

| Field | Content |
|---|---|
| `seq` | Sequence number, strictly increasing, no gaps |
| `time` | Server time in UTC, microseconds |
| `actor_id`, `actor_type` | User id, or `system` / `scheduler` / `operator`; never the email |
| `on_behalf_of` | Set for view-as, scheduled jobs (owner) and sandbox calls (running user) |
| `auth`, `auth_token_id` | `session`, `api_token` (with the token's id), `sandbox_token`, `service` |
| `source_addr` | Client address as seen by the gateway |
| `event` | Name from the catalogue below |
| `workspace_id`, `object_type`, `object_id` | Target |
| `outcome` | `success`, `denied`, `error` |
| `details` | Event-specific: the fields each event allows are listed in the catalogue's code (`datalab_api/audit/catalogue.py`); values are identifiers, counts, durations, booleans and names from a fixed vocabulary only, and the writer refuses anything else |
| `correlation_id` | Links to service logs and traces |
| `prev_hash`, `hash` | Chain (below) |

**Never in an entry** (`FR-WS-051`): data values, filter values typed by users, query text, secret
values, tokens, passwords, file contents. A query is recorded by its dataset ids, row count and
duration, not by its SQL.

## Event catalogue

| Area | Events |
|---|---|
| Authentication | `auth.sign_in`, `auth.sign_in_failed`, `auth.sign_out`, `auth.locked`, `auth.two_factor_changed`, `auth.password_reset`, `auth.session_revoked`, `auth.token_created`, `auth.token_revoked`, `auth.token_rejected` |
| Users and groups | `user.invited`, `user.created`, `user.deactivated`, `user.reactivated`, `user.deleted`, `user.attribute_changed`, `group.created`, `group.deleted`, `group.member_added`, `group.member_removed`, `user.platform_admin_changed` |
| Workspaces | `workspace.created`, `workspace.deleted`, `workspace.member_added`, `workspace.member_removed`, `workspace.role_changed`, `workspace.capability_changed`, `workspace.quota_changed`, `workspace.admin_taken`, `workspace.exported`, `workspace.imported` |
| Permissions | `permission.granted`, `permission.revoked`, `object.restricted_changed`, `object.shared_outside`, `object.owner_changed`, `admin.view_as_started`, `admin.view_as_ended` |
| Objects | `object.created`, `object.renamed`, `object.details_changed` (names of the changed fields), `object.moved`, `object.published`, `object.version_restored`, `object.deleted`, `object.restored`, `object.purged` |
| Documents | `document.token_refused` (a connection refused by the sync service: the reason, from a fixed list, and the document and user ids when known; no token) |
| Data rules | `rls.rule_created`, `rls.rule_changed`, `rls.rule_deleted`, `dataset.sensitive_changed`, `dataset.access_through_documents_changed`, `dataset.derived_released`, `dataset.version_pinned`, `dataset.version_unpinned` |
| Data access | `data.read` (one entry per user, dataset and 5-minute window, with query count and rows returned), `data.exported`, `data.denied`, `data.written` |
| Connections and secrets | `connection.created`, `connection.changed`, `connection.used` (per user and window), `connection.tls_verification_disabled`, `secret.created`, `secret.replaced`, `secret.deleted`, `secret.read` |
| Code | `code.kernel_started`, `code.kernel_stopped`, `code.executed` (per cell run: notebook, cell id, duration; not the source), `code.job_started`, `code.job_ended`, `environment.built`, `sandbox.started`, `sandbox.stopped` (kind, sandbox id and, for a stop, the reason: `requested`, `time_limit`, `resource_limit` or `orphaned`; no data value) |
| Machine learning | `model.registered`, `model.stage_changed`, `model.deleted`, `model.downloaded`, `prediction.batch_run` |
| Jobs | `schedule.created`, `schedule.changed`, `schedule.deleted`, `schedule.suspended`, `job.run`, `job.failed` |
| Platform | `settings.changed` (name of the setting, not secret values), `auth_settings.changed`, `egress.allow_list_changed`, `key.rotated`, `audit.exported`, `audit.retention_applied`, `audit.verified`, `audit.reanchored`, `backup.completed`, `restore.completed`, `upgrade.completed`, `operator.admin_reset` |
| Privacy | `privacy.export_requested`, `privacy.deletion_requested`, `privacy.deletion_completed` |

`connection.used` is written once per user, connection and five-minute window (`window_start`, in
seconds; `query_count` and `row_count` of the first use of the window); a refusal for lack of
`connection.use` is a denied `connection.used`. `connection.tls_verification_disabled` follows
`connection.created` or `connection.changed` when verification goes off.

Denied attempts are recorded for every action in the catalogue. Read access to documents
(`object.opened`) is recorded per user, object and day, to keep volume reasonable.

Adding an API endpoint that changes state requires declaring its audit event; a build check fails
if a state-changing endpoint has none.

## Writing

- The audit writer is a component of the API service; other services send their events to it.
  The sync service has no connection to it: it writes each refused `auth` or `refresh` to the
  database table `audit_inbox`, and the writer moves the rows into the chain as
  `document.token_refused` within 5 seconds and deletes them. A row is never trusted: the entry
  gets a reason from the fixed list (`malformed`, `key`, `signature`, `audience`, `issuer`,
  `expired`, `document`, `permission`; `invalid` for anything else) and identifiers only.
- The entry is written **in the same database transaction** as the action it records. If the audit
  entry cannot be written, the action fails. For `data.read` windows and denied attempts, which
  have no transaction of their own, entries are written asynchronously within 5 seconds and a loss
  is itself logged at restart.
- The database role of the API service has `INSERT` and `SELECT` on the audit table, no `UPDATE`,
  no `DELETE`. Retention is applied by a separate role used only by the retention job.

## Tamper evidence

```mermaid
flowchart LR
    E1["entry n-1<br/>hash H(n-1)"] --> E2["entry n<br/>hash = SHA-256( H(n-1) + canonical entry n )"] --> E3["entry n+1"]
    E2 --> CP["Daily checkpoint<br/>seq, hash, time<br/>HMAC with the audit key"]
    CP --> FW["Forwarded to the<br/>external collector"]
```

- Each entry's hash covers the previous hash and a canonical serialisation of its own fields, so
  changing, removing or inserting an entry breaks every later hash (`FR-WS-052`).
- Every day, and at every key rotation, a **checkpoint** records the last sequence number and
  hash, authenticated with HMAC-SHA-256 and the audit checkpoint key held on the secrets volume,
  outside the database. The API service records one when it starts and then every 24 hours, and
  does not start without a usable key. The latest checkpoint is also kept in the **anchor**, a
  file on a volume only the API service mounts (`DL_AUDIT_ANCHOR_PATH`): removing the newest
  entries together with their checkpoints from the database is still detected against it.
- **A checkpoint never vouches for a changed log.** Before recording one, the writer checks that
  the entry at the anchor's sequence number still has the anchor's hash and that the chain links
  from there to the last entry. If not, it records nothing, logs at level error, and records
  `audit.verified` with outcome `error`; later checkpoints keep refusing until the operator acts.
  A missing, unreadable or unauthentic anchor while the database holds checkpoints is refused the
  same way. The anchor is written only after the checkpoint's transaction has committed, never
  moves back, and its writers are serialised by a lock file next to it.
- **Re-anchoring.** After investigating, the operator runs `datalab doctor --re-anchor`: it
  verifies, records `audit.reanchored` with what the verification found (entry count, checkpoint
  count, first broken sequence number), checkpoints the current last entry and rewrites the
  anchor. Checkpoints then resume. The `audit.reanchored` entry, covered from then on by the
  chain and the new anchor, is the lasting record of the break; verification still reports it
  wherever the database keeps a checkpoint that disagrees. Re-anchoring accepts the state, it
  does not hide that something happened.
- **A refused checkpoint never blocks a key rotation:** `key.rotated` is recorded and the rotation
  succeeds, with a warning, so that someone who broke the chain cannot stop the rotation that
  answers the incident.
- Entries written since the last checkpoint are protected by the chain alone until the next one.
- Values are hashed in the form PostgreSQL returns them (addresses compressed and lower case,
  without a zone, which is refused; UUIDs, no negative zero), so verification recomputes the same bytes. A writer holds the chain's
  lock until its transaction ends: `record()` comes last before the commit, and a refused action
  is never recorded while a transaction that recorded is open.
- **Canonical form** hashed for each entry: its fields `seq`, `time` (UTC, microseconds),
  `actor_id`, `actor_type`, `on_behalf_of`, `auth`, `auth_token_id`, `source_addr`, `event`,
  `workspace_id`, `object_type`, `object_id`, `outcome`, `details`, `correlation_id`, as a JSON
  array of `[name, value]` pairs, keys sorted, no spaces, ASCII. The first entry's previous hash is
  32 zero bytes. Writers take a transaction-level advisory lock, so the sequence has no gap.
- `datalab doctor --verify-audit` and the administration screen recompute the chain and verify the
  checkpoints; the result is itself audited (`audit.verified`). A scheduled verification runs
  weekly and alerts platform administrators on failure.
- **Backup and restore:** the anchor is not backed up. `datalab restore`, and the automatic
  restore of `datalab upgrade`, verify the restored chain against its own latest checkpoint, then
  rewrite the anchor from that checkpoint and record `audit.verified`; a restored log that does
  not verify stops the restore (deployment.md, "Backup and restore").
- **Limit:** someone controlling both the database and the secrets volume can rebuild a consistent
  chain. Continuous forwarding to an external collector (below) is the control against that, and
  the health page warns when forwarding is not configured.

## Reading and exporting

| Who | Sees |
|---|---|
| Platform administrator | All entries (`FR-WS-053`) |
| Workspace administrator | Entries whose `workspace_id` is their workspace |
| User | Their own sign-ins, sessions and tokens, in their profile |

Search by time range, actor, event, object, outcome and address. Export as JSON lines or CSV, with
the chain hashes, is itself audited and needs re-authentication.

## Forwarding

Entries are forwarded continuously, in order, as JSON lines to syslog over TLS or to a file on a
mounted path (`FR-WS-054`). Delivery is at-least-once with the sequence number for de-duplication;
a backlog is kept and its size shown on the health page.

## Retention

- Default 1 year, configurable, minimum 90 days (`FR-WS-055`).
- The audit table is partitioned by month. The retention job drops whole months older than the
  limit, keeps their checkpoints, and writes
  `audit.retention_applied` with the range removed, so the chain remains verifiable from the oldest
  kept checkpoint.
- When a user account is deleted, audit entries keep the `actor_id`; the link from id to person is
  removed with the account ([privacy.md](privacy.md)).

## Verification

- A test per event: performing the action produces exactly the expected entry, and the entry
  contains none of a set of planted sensitive values.
- Tamper tests: modify, delete and insert an entry directly in the database; verification must
  report the first broken sequence number.
- Failure test: with the audit table made unwritable, state-changing requests fail.
