# Screens — workspace and platform administration (`SCR-ADM`)

## SCR-ADM-01 — Workspace members and roles

**Purpose:** decide who is in the workspace and what they can do. **Covers:** `FR-WS-023`,
`-031`…`-033`, `-036`, `-037`. Path: Workspace ▸ ⚙ ▸ Members.

```
+--------------------------------------------------------------------------+
| Sales team · Settings                                                    |
| Members | Permissions | Quotas | Secrets | Recycle bin                   |
+--------------------------------------------------------------------------+
| [ Add people or groups… ]  Role [ Viewer ▾ ]  [ Add ]     [ Filter… ]    |
|                                                                          |
| Name                    Type    Role              Added by      ⋯        |
| Amina Diallo            User    Administrator ▾   —             ⋯        |
| Lin Wei                 User    Editor ▾          Amina         ⋯        |
| Sales managers          Group   Viewer ▾          Amina         ⋯        |
|   12 members · from identity provider                                    |
+--------------------------------------------------------------------------+
```

- The role is changed in place; the last administrator cannot be demoted or removed.
- Row menu: `View as this user` (read-only preview of the workspace, banner "Viewing as Marc —
  Exit", audited — `FR-WS-037`), `What can they access?`, `Remove`.
- **Permissions tab:** a table of the additional permissions (`FR-WS-033`) — export data, see
  sensitive columns, run code, use GPU, use each connection, register and promote models — with a
  cell per role and overrides for specific users or groups.
- **Quotas tab:** bars of use against quota for storage, kernels, training jobs and GPU hours
  (`FR-WS-026`), with the largest consumers listed.
- **Secrets tab:** name, creator, last used; values can be set but never read back (`FR-NB-046`).
- **Recycle bin tab:** deleted objects with deletion date and days left; `Restore`, `Delete now`.

## SCR-ADM-02 — Row-level security rules

**Purpose:** restrict which rows each person sees. **Covers:** `FR-WS-040`…`-044`. Path: Dataset ▸
Security.

```
+--------------------------------------------------------------------------+
| ▤ sales › Security                                                       |
| Row-level security  [ On ]     Users matched by no rule see no rows.     |
+--------------------------------------------------------------------------+
| Rule                Applies to          Rows visible when          ⋯     |
| By region           Sales managers      [region] = USERATTRIBUTE("region")|
| Everything          Sales directors     TRUE                             |
| [ + Add rule ]                                                           |
+--------------------------------------------------------------------------+
| Test as  [ Marc Bernard ▾ ]   → rule "By region" · 3,412,008 of 100,000,000 rows |
| Preview:  id   region   date         amount                              |
|           7    West     2024-01-03   980.00                              |
+--------------------------------------------------------------------------+
| ☐ Allow people to see this data through documents shared with them       |
+--------------------------------------------------------------------------+
```

- A rule has a name, the users and groups it applies to, and a filter written with the expression
  input. A simple mode builds the filter from pickers ("column", "is", "user attribute" or
  "value") and shows the resulting expression.
- A user matched by several rules sees the union of their rows; the screen says so.
- **Test as** is always visible: pick a user to see which rules apply, the row count and a preview.
  A user with no rule shows "No rule applies: this user sees no rows."
- Turning security on with no rule asks to confirm, stating that nobody but administrators will see rows.
- Changes take effect on save and are audited; a banner reminds that caches are cleared.

## SCR-ADM-03 — Jobs

**Purpose:** see and control everything that runs in the background. **Covers:** `FR-WS-060`…`-066`,
`FR-ML-046`. Path: side bar ▸ Jobs.

```
+--------------------------------------------------------------------------+
| Jobs                                                                     |
| Runs | Schedules                Workspace [ All ▾ ] Type [ All ▾ ] Status [ All ▾ ] |
+--------------------------------------------------------------------------+
| Started      Job                       Type        Status        Duration |
| 02:00        orders                    Refresh     ⚠ Failed (3/3)  41 s   |
|   The database refused the connection: timeout.     [ Retry ] [ Logs ]   |
| 02:00        customers                 Refresh     ✓ Succeeded     2 m    |
| 02:02        customers_predictions     Prediction  ✓ Succeeded     38 s   |
| 14:02        Churn prediction #14      Training    ● Running 62 %  4 m    |
| —            Churn prediction #15      Training    ◷ Queued (2nd)  —      |
+--------------------------------------------------------------------------+
```

- Users see the jobs they own and those of workspaces they administer; platform administrators see all.
- A failed row expands to show the error and actions. Chained jobs are indented under their trigger.
- **Schedules tab:** one row per schedule: object, trigger (for example "Every day 02:00
  Europe/Paris", "After orders"), owner, next run, last result, on/off switch, `Run now`.
- **Schedule dialog** (opened from any schedulable object): trigger type — interval, fixed times
  with time zone, after another job; retries; notify on failure (in-app, email, webhook). It shows
  the next three run times in plain language.
- A schedule whose owner is deactivated is marked "Suspended — owner inactive" with `Take ownership`.

## SCR-ADM-04 — Audit log

**Purpose:** answer "who did what, when". **Covers:** `FR-WS-050`…`-055`. Path: Administration ▸ Audit.

```
+--------------------------------------------------------------------------+
| Audit log                                                    [ Export ▾ ] |
| Period [ Last 30 days ▾ ] User [ Any ▾ ] Action [ Data access ▾ ] Object [ salaries ✕ ] |
+--------------------------------------------------------------------------+
| Time                User           Action        Object         Via       Result |
| 12 Mar 14:02:11     Marc Bernard   Read data     ▤ salaries     Dashboard ✓      |
| 12 Mar 13:48:30     Lin Wei        Export        ▤ salaries     Notebook  ✕ Denied|
| 11 Mar 09:15:02     Amina Diallo   Change rule   ▤ salaries     —         ✓      |
+--------------------------------------------------------------------------+
| 3 of 3 entries                                                           |
+--------------------------------------------------------------------------+
```

- Filters: period, user, action category, object, workspace, result, source address.
- Selecting an entry opens a detail panel with all fields and a link to the object. Entries never
  contain data values.
- Export to CSV and JSON lines of the filtered result; the export itself is audited.
- Workspace administrators reach the same screen from workspace settings, limited to their workspace.
- The table is read-only: there is no edit or delete action anywhere on this screen.

## SCR-ADM-05 — Platform administration

**Purpose:** configure the deployment. **Covers:** `FR-WS-020`, `-021`, `-025`, `-080`,
`FR-NB-042`, `-044`. Path: side bar ▸ Administration.

| Section | Content |
|---|---|
| Users | Table: name, email, origin (local or provider), groups, last sign-in, status. Invite, deactivate (confirms that sessions and tokens end and scheduled jobs are suspended), reassign documents, delete |
| Groups | Local groups and groups from the identity provider (read-only membership) |
| Authentication | Enable local accounts and OpenID Connect; provider settings with a `Test sign-in`; password policy; two-factor requirement; session durations. Disabling a method is refused if it would lock out every administrator |
| Workspaces | All workspaces with owner, size and activity; quotas per workspace; who may create workspaces |
| Environments | Named Python environments: package list with versions, build status and log; default environment; package repository address (`FR-NB-042`) |
| Network | Allowed outgoing destinations for kernels, webhooks and connections (`FR-NB-044`, `NFR-SEC-022`); mail server with `Send test email` |
| Audit | `SCR-ADM-04` |
| Health | Status of each service, version, queue lengths, storage use, GPU presence, last backup time; licence notices of bundled components |

- Every settings form states the effect of a change before saving, and risky changes (authentication,
  network) require typing the administrator's password again.
