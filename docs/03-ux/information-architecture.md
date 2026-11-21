# Information architecture

## Site map

```mermaid
flowchart TD
    signin[Sign in] --> home[Home]
    home --> search[Search results]
    home --> ws[Workspace browser]
    home --> jobs[Jobs]
    home --> admin[Platform administration]
    home --> profile[User settings]

    ws --> folder[Folder]
    ws --> wsset[Workspace settings]
    wsset --> members[Members and roles]
    wsset --> quotas[Quotas and usage]
    wsset --> secrets[Secrets]
    wsset --> bin[Recycle bin]

    folder --> conn[Connection]
    folder --> recipe[Recipe editor]
    folder --> dataset[Dataset page]
    folder --> model[Data model editor]
    folder --> sheet[Sheet editor]
    folder --> dash[Dashboard editor / viewer]
    folder --> nb[Notebook editor / report]
    folder --> exp[Experiment]
    folder --> reg[Registered model]

    recipe --> dataset
    dataset --> rls[Row-level security rules]
    dataset --> lineage[Lineage graph]
    exp --> run[Run page]
    exp --> compare[Run comparison]
    run --> reg
    reg --> predict[Batch prediction]

    admin --> users[Users and groups]
    admin --> auth[Authentication]
    admin --> envs[Environments]
    admin --> audit[Audit log]
    admin --> health[System health]
```

## Object types

Every object lives in a workspace folder and appears in the workspace browser with its type icon.

| Type | Icon name | Opens in | Created from |
|---|---|---|---|
| Connection | `plug` | Connection dialog | New ▸ Connection |
| Recipe | `list-steps` | Recipe editor | New ▸ Dataset, or from a connection table or file |
| Dataset | `table` | Dataset page | Publishing a recipe; saving from a notebook; batch prediction |
| Data model | `diagram` | Model editor | New ▸ Data model |
| Sheet | `grid` | Sheet editor | New ▸ Sheet; "Open in sheet" on a dataset |
| Dashboard | `chart` | Dashboard viewer (editors: editor) | New ▸ Dashboard; "Create dashboard" on a dataset or model |
| Notebook | `notebook` | Notebook editor | New ▸ Notebook; "Open in notebook" on a dataset |
| Experiment | `flask` | Experiment page | New ▸ Experiment; "Train a model" on a dataset |
| Registered model | `cube` | Model page | Registering a run |

A recipe and the dataset it produces are shown as one row in the browser (the dataset), with
"Edit recipe" as an action. This keeps the list short for viewers, who never see recipes.

## URL scheme

URLs are stable and shareable (`FR-NAV-005`). Identifiers are opaque; names never appear in URLs.

| Screen | Path |
|---|---|
| Home | `/` |
| Search | `/search?q=…` |
| Workspace browser | `/w/{workspace}` and `/w/{workspace}/f/{folder}` |
| Connection | `/w/{workspace}/connections/{id}`: the workspace browser with the connection dialog open (#63) |
| Workspace settings | `/w/{workspace}/settings/{members\|quotas\|secrets\|bin}` |
| Dataset page | `/w/{workspace}/datasets/{id}/{overview\|columns\|refreshes\|lineage\|security}` |
| Recipe editor | `/w/{workspace}/datasets/{id}/recipe` |
| Data model | `/w/{workspace}/models/{id}` |
| Sheet | `/w/{workspace}/sheets/{id}?tab={tab}` |
| Dashboard | `/w/{workspace}/dashboards/{id}/{page}` — add `/edit` for the editor; filter state in the query string (`FR-DASH-048`) |
| Notebook | `/w/{workspace}/notebooks/{id}` — add `/report` for the published report |
| Experiment | `/w/{workspace}/experiments/{id}` |
| Run | `/w/{workspace}/experiments/{id}/runs/{run}` |
| Run comparison | `/w/{workspace}/experiments/{id}/compare?runs=a,b,c` |
| Registered model | `/w/{workspace}/registry/{id}/v/{version}` |
| Jobs | `/jobs` |
| Platform administration | `/admin/{users\|groups\|auth\|workspaces\|environments\|network\|audit\|health}` |
| User settings | `/settings/{profile\|sessions\|tokens\|preferences}` |

## Application shell

Present on every screen except sign-in and full-screen presentation.

```
+----+------------------------------------------------------------------+
| DL | [ Search everything…                 Ctrl+K ]   (?) (bell) (AM) |  top bar, 40 px
+----+------------------------------------------------------------------+
| ⌂  |                                                                  |
| ★  |                                                                  |
|----|                                                                  |
| S  |                      screen content                              |
| F  |                                                                  |
| P  |                                                                  |
|----|                                                                  |
| ⏱  |                                                                  |
| ⚙  |                                                                  |
+----+------------------------------------------------------------------+
 side bar: collapsed 48 px (icons), expanded 220 px (icons and labels)
```

- **Side bar, top to bottom:** Home, Favourites; then the list of the user's workspaces (personal
  workspace last); then Jobs, and Platform administration (administrators only).
- **Top bar:** logo (to Home), global search (`FR-NAV-003`), help, notifications, user menu
  (settings, language, theme, density, sign out).
- The side bar collapses to icons automatically inside editors to give room to the document.
- Under 768 px width the side bar becomes a drawer opened from a menu button.

## Editor frame

The recipe, data model, sheet, dashboard and notebook editors, and the experiment setup, all use
the same frame. The same control is in the same place in every editor (`NFR-USE-005`).

```
+--------------------------------------------------------------------------+
| ← | Title ✎ | Draft · saved        (AM)(LW) | 💬 | ⟲ History | Share | Publish |   document bar
+--------------------------------------------------------------------------+
| toolbar: actions specific to the editor                                  |
+-----------+------------------------------------------------+-------------+
|           |                                                |             |
| left      |                 main area                      | right       |
| panel     |                                                | panel       |
|           |                                                |             |
+-----------+------------------------------------------------+-------------+
| status bar: messages · engine activity · connection state                |
+--------------------------------------------------------------------------+
```

| Region | Content, identical across editors |
|---|---|
| Document bar, left | Back to folder; title (click to rename); state: `Draft`, `Published`, `Unpublished changes`; save state: `Saved`, `Saving…`, `Offline — changes kept` (`FR-COLLAB-006`) |
| Document bar, right | Avatars of people present (`FR-COLLAB-004`); comments (`FR-COLLAB-008`); history (`FR-VER-001`); Share (`FR-WS-032`); primary button `Publish` (`FR-VER-003`) — replaced by `Run all` in notebooks |
| Left panel | What you pick from: fields, steps, cells outline, datasets. Collapsible, resizable. |
| Main area | The document itself |
| Right panel | Properties of what is selected. Collapsible, resizable. |
| Status bar | Last message; running queries with cancel; row counts; connection state |

There is no Save button: changes are saved continuously, and `Publish` is the explicit act that
makes them visible to viewers.

## Form / code switch

Wherever a graphical step or cell appears (recipes, notebooks, machine learning), the same
three-position switch is shown at the top right of the step:

```
[ Form | Split | Code ]
```

- **Form:** the form only. Default for graphical steps.
- **Split:** form on the left, generated code on the right, both live.
- **Code:** the code editor only. A code step has only this position; the other two are disabled
  with the tooltip "This step was written by hand and has no form".

The switch position is remembered per user. Behaviour on code edits is specified in
[user-flows.md](user-flows.md#graphical-step-and-code-step).
