# Privacy and GDPR

DataLab is software that an organisation runs on its own servers. Under the GDPR the organisation
is the **controller** of the personal data it puts in DataLab; the DataLab project processes
nothing and receives nothing (`FR-WS-082`). This page specifies what the product does so that the
organisation can meet its obligations. It is not legal advice.

Two kinds of personal data are involved:

| Kind | Examples | Who decides |
|---|---|---|
| **Account data**: about DataLab's users | Name, email, groups, sign-in history, actions in the audit log | Defined by DataLab; specified here |
| **Business data**: inside datasets | Customers, employees, patients… whatever the organisation loads | Entirely the organisation; DataLab provides tools |

## Account data inventory

This table is the record of what DataLab stores about its users (`NFR-SEC-038`). Adding a field
requires updating it.

| Data | Where | Purpose | Kept until |
|---|---|---|---|
| Email, display name, language and regional settings, avatar initials | PostgreSQL (`USER`), identity server | Identify the user, sign-in, notifications | Account deletion |
| Password hash, two-factor secret, recovery codes | Identity server database | Authentication | Account deletion or change |
| Group memberships, user attributes | PostgreSQL, identity server | Permissions, row-level security | Removed or account deletion |
| Sessions: address, browser, times | PostgreSQL | Security, session list | Expiry + 30 days |
| Audit entries: user id, address, action, object | PostgreSQL (`AUDIT_EVENT`) | Security and accountability | Audit retention (default 1 year) |
| Authorship: owner, last editor, version author, comments, cell runner | PostgreSQL, documents | Collaboration, history | Object deletion, or pseudonymised at account deletion |
| Presence: who is in a document, cursor | Valkey, memory | Collaboration | Seconds |
| Service logs: user id (never email), address | Standard output of containers | Operation | Operator's log retention |
| Notification emails | Sent through the organisation's mail server | Notifications | Not stored by DataLab |

Minimisation rules:

- No data is collected beyond this table: no usage analytics, no tracking, no third-party request.
- Logs, traces and metrics carry user ids, not names or emails.
- The audit log holds no data values ([audit.md](audit.md)).
- Cookies: one session cookie and one preference cookie, both strictly necessary; no consent
  banner is needed for them.

## Rights of DataLab users

| Right | Function |
|---|---|
| Information (`FR-WS-089`) | A privacy page, editable by the platform administrator, linked from the sign-in screen and the profile; ships with the inventory above as default text |
| Access and portability (`FR-WS-084`) | *Profile → Export my data* produces an archive (JSON): profile, groups, attributes, sessions, tokens (metadata), own audit entries, list of owned objects, comments. Generated as a background job, available for 7 days, audited |
| Rectification | Users edit their display name and settings; email changes go through an administrator or the identity provider |
| Erasure (`FR-WS-084`) | *Profile → Request account deletion* notifies platform administrators, who confirm in the administration screen. See the procedure below |
| Restriction | An administrator can deactivate an account without deleting it |

### Account deletion procedure

1. Owned objects are reassigned to another user chosen by the administrator, or deleted
   (`FR-WS-021`); the personal workspace is deleted unless reassigned.
2. Sessions, tokens, schedules owned by the user, two-factor secrets and the identity server
   account are deleted.
3. The `USER` row is replaced by a **tombstone**: the id is kept, name becomes "Deleted user",
   email and attributes are erased. Authorship and audit entries keep pointing to the id, which no
   longer identifies a person inside DataLab.
4. The deletion is audited with the tombstone id only.
5. Backups made before the deletion still contain the data until they expire; the administrator
   guide states the backup retention so the controller can inform the person. After a restore, the
   list of deletions made since the backup (kept as tombstone ids and dates, without personal data,
   outside the backup scope) is re-applied automatically.

## Tools for business data

| Need | Function |
|---|---|
| Know where personal data is | Columns can be marked **personal** (`FR-WS-085`) and, more strictly, **sensitive** (`FR-PREP-068`), with a category (identifier, contact, financial, health, other). The catalogue filters datasets containing personal columns, and lineage shows every dataset, model and dashboard derived from them (`FR-LIN`) |
| Limit who sees it | Permissions, row-level security, sensitive-column masking ([authorization.md](authorization.md)) |
| Record of processing (`FR-WS-086`) | *Administration → Personal data report*: datasets with personal columns, their source connection, owner, description, who has access, refresh schedule and retention. Exportable; the organisation uses it for its own register |
| Storage limitation (`FR-WS-087`) | A dataset can have a **retention rule**: a date column and a duration; rows older than the limit are dropped at each refresh. Old extract versions are removed by the version retention setting. Notebook outputs, exports and caches have configurable lifetimes |
| Erasure of a person in business data | Deletion happens in the source; the next refresh removes the rows from the extract. *Purge versions now* (`FR-WS-088`) on a dataset removes old versions, cached results and derived exports immediately. The lineage view lists derived datasets and notebook outputs to refresh or clear. Uploaded files are replaced by the user |
| Pseudonymisation | Recipe steps for hashing with a workspace-secret salt, masking and generalising values (in the standard step list) |
| Accountability | Audit of data access and exports per dataset and user |
| Transfers | None by DataLab. Data leaves the server only through exports by users, outgoing connections the administrator allowed, and backups |
| Breach handling | Audit search and export; forwarding to the organisation's monitoring; the health page shows failed sign-ins and denied access trends |

Limits to state clearly in the user documentation:

- Data files are **not encrypted at rest** by DataLab (see
  [secrets-and-crypto.md](secrets-and-crypto.md)). A controller processing sensitive categories
  should encrypt the volume.
- Trained models, notebook variables and cached cell outputs may contain or reveal personal data
  from their training set; erasure in a dataset does not retrain models. The lineage view shows
  which models were trained on which dataset versions.
- Free-text columns are not scanned for personal data in R1.

## Design-time checks

- Any work package that stores a new field about a user updates the inventory and the export and
  deletion functions; a test compares the columns of user-related tables with the inventory.
- An end-to-end test creates a user, generates activity, exports their data, deletes the account
  and verifies that the email and name appear nowhere in PostgreSQL, the identity server or new
  log lines.
