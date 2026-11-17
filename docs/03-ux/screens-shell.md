# Screens — shell, home and workspace (`SCR-SHELL`)

The application shell and editor frame are defined in
[information-architecture.md](information-architecture.md).

## SCR-SHELL-01 — Sign in

**Purpose:** authenticate. **Covers:** `FR-WS-001`…`-005`, `-008`.

```
+------------------------------------------+
|                 DataLab                  |
|                                          |
|  [ Continue with <provider name>      ]  |   shown when OIDC is enabled
|  ---------------- or -----------------   |
|  Email     [                          ]  |   shown when local accounts are enabled
|  Password  [                          ]  |
|  [ Sign in ]          Forgot password?   |
|                                          |
|  English ▾                               |
+------------------------------------------+
```

- This screen is served by the bundled identity server (Keycloak) with the DataLab theme: same
  tokens, fonts and languages as the application
  ([ADR-0013](../02-architecture/adr/0013-authentication.md)). In external-only mode the user is
  sent straight to the organisation's provider.
- If only one method is enabled, the other block and the separator are not shown.
- After a correct password, a second step asks for the one-time code when two-factor is on.
- Errors never say whether the email exists: "Email or password is incorrect."
- A locked account gets the same message as a wrong password, which says that after several
  attempts the user should wait a few minutes: naming the lock would tell that the email exists
  (`T-NET-07`).
- After sign-in the user returns to the link they first asked for.
- **First run:** when no user exists, this screen is replaced by "Create the first administrator",
  which asks for the one-time setup code printed by the installer.
- A `Privacy notice` link under the form opens the notice written by the platform administrator
  (`FR-WS-089`); it is hidden when no notice has been written.

## SCR-SHELL-02 — Home

**Purpose:** resume work. **Covers:** `FR-NAV-001`, `FR-COLLAB-009`.

```
+------------------------------------------------------------------+
| Good morning, Amina                                   [ New ▾ ]  |
|                                                                  |
| Recent                                                           |
| [▦ Q3 overview ] [▤ sales     ] [▣ Churn analysis] [▦ Pipeline ] |
|   Dashboard        Dataset        Notebook           Dashboard   |
|   Sales · 2 h      Sales · 2 h    Sales · 1 d        Fin. · 3 d  |
|                                                                  |
| Favourites                           | Needs attention           |
| ★ Q3 overview        Dashboard       | ⚠ Refresh failed: orders  |
| ★ Sales model        Data model      | 💬 Lin mentioned you in…  |
| ★ churn-model        Model           | ⏳ Training: run 14, 62 % |
+------------------------------------------------------------------+
```

- **Recent:** the 8 documents last opened by the user, across workspaces.
- **Needs attention:** failed jobs the user owns, unread mentions, running training jobs.
- **Empty state (new user):** three cards — "Upload a file", "Connect a database", "Explore the
  sample workspace" (`NFR-USE-008`).

## SCR-SHELL-03 — Workspace browser

**Purpose:** find and create objects in a workspace. **Covers:** `FR-NAV-002`, `-004`, `-005`,
`FR-VER-004`, `FR-WS-031`.

```
+--------------------------------------------------------------------------+
| Sales team  ›  Reports                              [ New ▾ ]  [ ⚙ ]    |
| [ Filter by name… ]  Type: All ▾   Owner: Anyone ▾   Tag: Any ▾   ≡ ▦   |
+----------------+---------------------------------------------------------+
| ▾ Sales team   |   Name ▲             Type        Owner    Updated   ⋯  |
|   ▸ Data       | ▢ ▤ sales            Dataset     Amina    2 h ago   ⋯  |
|   ▾ Reports    | ▢ ◈ Sales model      Data model  Amina    1 d ago   ⋯  |
|     ▸ Archive  | ▢ ▦ Q3 overview ★    Dashboard   Amina    1 d ago   ⋯  |
|   ▸ ML         | ▢ ▣ Churn analysis   Notebook    Lin      3 d ago   ⋯  |
|                | ▢ ⬡ churn-model      Model       Lin      3 d ago   ⋯  |
|                |                                                         |
+----------------+---------------------------------------------------------+
| 5 items                                                                  |
+--------------------------------------------------------------------------+
```

- **Left:** folder tree of the workspace. Folders accept drops.
- **`New ▾` menu:** Dataset (Upload file / From connection / From existing datasets), Connection,
  Data model, Sheet, Dashboard, Notebook, Experiment, Folder. Entries the user may not create are hidden.
- **Row click** opens the object. **Row menu `⋯`:** Open, Open in ▸ (sheet, notebook, new
  dashboard — for datasets and models), Rename, Move, Duplicate, Share, Add to favourites, View
  lineage, Details, Delete.
- **Selection** of several rows shows a bulk bar: Move, Tag, Delete.
- **Dataset rows** show a status chip when the last refresh failed or the data is stale.
- **Viewers** see only published documents and do not see connections or recipes.
- **`⚙`** opens workspace settings (administrators only).
- Dropping a file on the list starts the file import (`SCR-PREP-02`).
- **Empty folder:** "This folder is empty. Create something or drop a file here." with `New ▾`.

## SCR-SHELL-04 — Search

**Purpose:** find any object the user may see. **Covers:** `FR-NAV-003`.

- Opened by Ctrl/Cmd+K as a palette over the current screen; Enter on the query opens the full
  results page.
- Palette: results grouped by type, 5 per group, with workspace and folder; below the results,
  commands of the current screen ("Publish", "Add step: Filter…").
- Results page: filters by type, workspace, owner, tag; matches on column names say which column matched.
- **No result:** "Nothing matches 'xyz' in what you can access."

## SCR-SHELL-05 — Share dialog

**Purpose:** give access to one object. **Covers:** `FR-WS-032`, `-034`…`-036`.

```
+------------------------------------------------------+
| Share "Q3 overview"                               ✕  |
| [ Add people or groups…                ] [ Can view ▾]|
|                                                      |
| Who has access                                       |
| (AM) Amina Diallo        Owner                       |
| 👥  Sales team (group)   Can view  ▾   direct        |
| 👥  Editors of workspace Can edit      from workspace|
|                                                      |
| ⚠ 3 people in "Sales team" cannot see dataset        |
|   "sales" and will see empty visuals.   [ Fix… ]     |
|                                                      |
| [ Copy link ]                              [ Done ]  |
+------------------------------------------------------+
```

- Levels: Can view, Can edit, Can manage. Inherited access is shown with its origin and cannot be
  removed here; a link leads to where it is set.
- The warning appears when a grantee lacks access to an underlying dataset (`FR-WS-035`). `Fix…`
  offers: grant view on the dataset, or allow access through documents (if the user manages the dataset).
- When the dataset has row-level security, a note says "Each person sees only the rows their rules allow."
- **Restricted** (`FR-WS-038`): a switch `Restrict access`, available on folders and objects to
  users with manage permission. Turning it on states the effect before saving: "Workspace roles
  will no longer give access. Only the people listed here keep access; workspace administrators
  can still manage it." Lines "from workspace" disappear from the list. A restricted folder or
  object shows a lock icon in the workspace browser (`SCR-SHELL-03`) and in breadcrumbs; users
  without access do not see it at all.

## SCR-SHELL-06 — History panel

**Purpose:** browse and restore versions. **Covers:** `FR-VER-001`, `-002`.

- Opens as the right panel of any editor. Versions grouped by day; each shows time, author(s),
  and name if named. Published versions carry a `Published` chip.
- Selecting a version shows it read-only in the main area, with a banner: "Viewing version of
  12 March 14:02 — `Restore this version` · `Compare with current` · `Close`".
- Compare: changed elements are outlined in the main area and listed in the panel.

## SCR-SHELL-07 — Comments panel

**Purpose:** discuss in context. **Covers:** `FR-COLLAB-008`, `-009`.

- A comment marker appears on the anchored element (cell, visual, step, notebook cell).
- The right panel lists threads; filter: open / resolved / mentioning me. Selecting a thread
  scrolls to and highlights its anchor.
- `@` opens a member picker. If the mentioned person cannot open the document, the picker says so
  and offers to share.

## SCR-SHELL-08 — Lineage graph

**Purpose:** see where data comes from and what depends on it. **Covers:** `FR-LIN-001`…`-003`.

```
 [⛁ Postgres: crm] ─┐
                     ├─▶ [▤ orders] ─┬─▶ [◈ Sales model] ─┬─▶ [▦ Q3 overview]
 [🗎 targets.xlsx] ──┘               │                    └─▶ [▥ Budget sheet]
                                     └─▶ [▣ Churn analysis] ─▶ [▤ predictions]
```

- Left-to-right graph centred on the current object; nodes are clickable when the user may open
  them, otherwise shown as "Restricted object".
- Controls: expand upstream/downstream one level, fit, filter by type.
- The same graph is shown in the confirmation dialog before deleting an object that others use.

## SCR-SHELL-09 — User settings

Tabs: **Profile** (name, picture, personal data export, account deletion — `FR-WS-084`; link to
the privacy notice — `FR-WS-089`);
**Preferences** (language, regional format, theme, density, form/code default); **Sessions**
(list, revoke — `FR-WS-005`); **API tokens** (create with scope and expiry, shown once, revoke —
`FR-WS-007`); **Security** (password, two-factor — `FR-WS-003`).
