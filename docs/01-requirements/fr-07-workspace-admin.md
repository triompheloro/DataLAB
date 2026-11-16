# Workspace & Administration — `FR-WS`

## Authentication

| ID | Requirement | Release |
|---|---|---|
| FR-WS-001 | Users sign in with a local account (email and password) or through an OpenID Connect identity provider. A platform administrator enables either or both. | R1 |
| FR-WS-002 | Local passwords follow a configurable policy (minimum length 12 by default) and are checked against a list of common passwords shipped with the product. | R1 |
| FR-WS-003 | Local accounts support two-factor authentication with a time-based one-time code; a platform administrator can make it mandatory. | R1 |
| FR-WS-004 | Repeated failed sign-ins are slowed down and the account is temporarily locked; the user and administrators are informed. | R1 |
| FR-WS-005 | Sessions expire after a configurable idle time and a maximum lifetime. A user can list and revoke their own sessions. | R1 |
| FR-WS-006 | With OpenID Connect, user accounts are created on first sign-in and group membership is read from the provider's claims. | R1 |
| FR-WS-007 | Users can create personal API tokens with an expiry date and a scope; tokens are shown once and can be revoked. | R1 |
| FR-WS-008 | Local password reset by email link when a mail server is configured, otherwise by an administrator. | R1 |
| FR-WS-009 | SAML 2.0 sign-in, and user and group provisioning through SCIM. | R2 |

## Users, groups and workspaces

| ID | Requirement | Release |
|---|---|---|
| FR-WS-020 | A platform administrator can invite, deactivate and delete users, and create groups of users. | R1 |
| FR-WS-021 | Deactivating a user ends their sessions and tokens immediately; their documents remain and can be reassigned. | R1 |
| FR-WS-022 | A user allowed to do so can create workspaces; the creator becomes its workspace administrator. | R1 |
| FR-WS-023 | A workspace administrator adds users and groups as members with a role: administrator, editor or viewer. | R1 |
| FR-WS-024 | Every user has a personal workspace visible only to them. | R1 |
| FR-WS-025 | A platform administrator sets per-workspace quotas: storage, number and size of kernels, concurrent training jobs, GPU access. | R1 |
| FR-WS-026 | A workspace administrator can see the workspace's storage and compute use against its quotas. | R1 |

## Permissions

| ID | Requirement | Release |
|---|---|---|
| FR-WS-030 | Access is denied unless granted. Every request is checked on the server; the interface only hides what the server would refuse. | R1 |
| FR-WS-031 | Workspace roles give default permissions on all objects of the workspace: viewer (read published documents), editor (create and edit), administrator (manage members, security and schedules). | R1 |
| FR-WS-032 | Permissions can be set per folder and per object, for users and groups: view, edit, manage. Folder permissions are inherited by their content. | R1 |
| FR-WS-033 | Separate permissions control: using a connection, exporting data, seeing sensitive columns, running code, using a GPU, registering and promoting models. | R1 |
| FR-WS-034 | A document can be shared with a user outside the workspace, who then sees only that document. Access to its data follows `FR-WS-035`. | R1 |
| FR-WS-035 | A user sees the data in a shared document only if they also have view permission on the underlying dataset, or if the dataset's owner allows access through documents. | R1 |
| FR-WS-036 | A "who can access this" panel on every object lists the users and groups with access and the reason (role, folder or direct grant). | R1 |
| FR-WS-037 | An administrator can view DataLab as another user sees it, read-only, to verify permissions. This is audited. | R1 |
| FR-WS-038 | A folder or object can be marked restricted: workspace roles then give no access to it and only explicit grants apply; workspace administrators keep management rights. | R1 |

## Row-level security

| ID | Requirement | Release |
|---|---|---|
| FR-WS-040 | A workspace administrator defines row-level security rules on a dataset: a filter expression (`FR-EXPR`) assigned to users or groups. | R1 |
| FR-WS-041 | A rule's expression can use attributes of the current user (email, groups, custom attributes) to filter rows dynamically. | R1 |
| FR-WS-042 | Rules apply to every access path: dashboards, sheets, notebooks, exports, the API and batch prediction. | R1 |
| FR-WS-043 | Rules propagate along model relationships (`FR-MODEL-008`). | R1 |
| FR-WS-044 | When a dataset has rules, a user matched by no rule sees no rows. | R1 |
| FR-WS-045 | Results of queries are cached per security context, so one user never receives another's rows. | R1 |
| FR-WS-046 | A recipe or notebook that reads a secured dataset and publishes a new dataset runs with its author's rights; the new dataset is flagged as derived from secured data and is private to its author until an administrator sets its rules. | R1 |

## Audit

| ID | Requirement | Release |
|---|---|---|
| FR-WS-050 | The system records in the audit log: sign-ins and failures, permission and role changes, creation, modification, deletion, publication, sharing and export of objects, data access by dataset, code execution, connection use, model stage changes and administrative actions. | R1 |
| FR-WS-051 | Each entry holds the time, user, source address, action, object and outcome. It never holds data values or secrets. | R1 |
| FR-WS-052 | Audit entries cannot be modified or deleted through the application; tampering is detectable. | R1 |
| FR-WS-053 | Platform administrators can search and filter the audit log and export it. Workspace administrators see the entries of their workspace. | R1 |
| FR-WS-054 | The audit log can be forwarded continuously to an external system (syslog or file in JSON lines). | R1 |
| FR-WS-055 | Audit retention is configurable (default 1 year). | R1 |

## Schedules and notifications

| ID | Requirement | Release |
|---|---|---|
| FR-WS-060 | An editor can schedule a dataset refresh, a notebook run or a batch prediction: at an interval, at fixed times with a time zone, or after another job succeeds. | R1 |
| FR-WS-061 | A scheduled job runs with the rights of its owner; if the owner is deactivated the job is suspended and administrators are notified. | R1 |
| FR-WS-062 | A jobs page lists scheduled and past executions with status, duration and logs, and allows run now, pause and retry. | R1 |
| FR-WS-063 | Failed jobs are retried a configurable number of times, then notify the owner. | R1 |
| FR-WS-064 | Notifications appear in the application, and by email when a mail server is configured. | R1 |
| FR-WS-065 | Jobs can call an outgoing webhook on success or failure, to destinations allowed by the platform administrator. | R1 |
| FR-WS-066 | A platform administrator can limit the hours and the concurrency of scheduled jobs. | R1 |

## Platform administration

| ID | Requirement | Release |
|---|---|---|
| FR-WS-080 | An administration area covers: users and groups, authentication, workspaces and quotas, environments, mail server, allowed network destinations, licence notices, and system health. | R1 |
| FR-WS-081 | Every operation available in the interface is available through a documented, versioned HTTP API using the same permissions. | R1 |
| FR-WS-082 | The platform sends no usage data anywhere. The interface loads no resource from outside the deployment. | R1 |
| FR-WS-083 | A workspace can be exported to and imported from an archive (documents and definitions, with or without data), to move it between deployments. | R1 |
| FR-WS-084 | A user can export their personal data and request deletion of their account. | R1 |
| FR-WS-085 | A column can be tagged as personal data with a category (identifier, contact, financial, health, other); the catalogue can be filtered on it and the tag follows lineage. | R1 |
| FR-WS-086 | A platform administrator can produce a personal data report: datasets with personal columns, their source, owner, who has access, refresh schedule and retention. | R1 |
| FR-WS-087 | A dataset can have a retention rule (a date column and a duration); rows older than the limit are removed at each refresh. | R1 |
| FR-WS-088 | A user with manage permission on a dataset can purge its previous versions, cached results and derived exports immediately. | R1 |
| FR-WS-089 | A privacy notice, editable by the platform administrator, is linked from the sign-in screen and the profile. | R1 |
