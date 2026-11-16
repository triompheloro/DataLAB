# Screens — Connect & Prepare, Data Model (`SCR-PREP`, `SCR-MODEL`)

## SCR-PREP-01 — Connection dialog

**Purpose:** create or edit a connection. **Covers:** `FR-PREP-004`…`-009`.

```
+----------------------------------------------------+
| New connection                                  ✕  |
| Type      ( PostgreSQL ) ( MySQL ) ( SQL Server )  |
| Name      [ CRM database                        ]  |
| Host      [ db.internal            ] Port [ 5432 ] |
| Database  [ crm                                 ]  |
| User      [ datalab_reader                      ]  |
| Password  [ ••••••••                            ]  |
| ▸ Security (TLS mode, certificate authority)       |
|                                                    |
| ✓ Connected in 84 ms — 42 tables visible           |
| [ Test connection ]            [ Cancel ] [ Save ] |
+----------------------------------------------------+
```

- `Save` is enabled only after a successful test of the current values.
- On edit, the password field is empty with the placeholder "Unchanged"; the stored value is never
  shown (`FR-PREP-006`).
- Test failure shows the driver's message and a hint for the common causes (host unreachable,
  authentication, TLS).
- After saving: the connection page lists schemas and tables with a row preview and
  "Create dataset from this table".

## SCR-PREP-02 — File import

**Purpose:** check how a file is read before building on it. **Covers:** `FR-PREP-001`…`-003`.

```
+--------------------------------------------------------------------------+
| Import sales.csv (148 MB)                                                |
+--------------------------+-----------------------------------------------+
| Encoding   [ UTF-8    ▾] | Preview — first 200 rows                      |
| Delimiter  [ ;        ▾] | # id   A region  📅 date      # amount        |
| Quote      [ "        ▾] | 1      West      2024-01-03   1 250,00        |
| Header row [ 1        ▾] | 2      North     2024-01-03     310,50        |
| Decimal    [ ,        ▾] | …                                             |
| Skip rows  [ 0         ] |                                               |
|                          | ⚠ 12 values in "amount" are not numbers  View |
| Dataset name             |                                               |
| [ sales                ] |                                               |
+--------------------------+-----------------------------------------------+
| [ Cancel ]                  [ Publish directly ] [ Continue to recipe ]  |
+--------------------------------------------------------------------------+
```

- Every detected setting is marked "detected" until the user changes it; the preview updates on
  each change.
- Clicking a column's type icon changes its type. Values that do not fit the type are counted and
  can be viewed.
- Excel files replace the left settings with: sheet, table or range, header row.
- Upload progress is shown with speed and cancel; the preview appears as soon as the first part is
  received.

## SCR-PREP-03 — Recipe editor

**Purpose:** build a dataset step by step, by form or by code. **Covers:** `FR-PREP-020`…`-048`,
`FR-CODE-001`…`-009`. Uses the editor frame.

```
+--------------------------------------------------------------------------------+
| ← | sales ✎ | Draft · saved                (AM)(LW) | 💬 | ⟲ | Share | Publish |
+--------------------------------------------------------------------------------+
| + Add step ▾ | Columns ▾ Rows ▾ Values ▾ Combine ▾ Reshape ▾ </> Code | ⚙ Params|
+----------------+-----------------------------------------------+---------------+
| STEPS          | Preview after step 4 · sample: first 10,000 ▾ | Fill empty    |
| 1 ⛁ Source     |-----------------------------------------------| [Form|Split|Code]
| 2 ▽ Filter     | # id    A region    A country    # amount     |               |
| 3 ⧉ Remove dup.| ▂▅▇▅▂   ▇▅▃▂        ▇▂▁          ▁▃▇▅▂        | Column        |
| 4 ✎ Fill empty◀| 0 empty 0 empty     0 empty      12 empty     | [ country  ▾] |
| 5 ⋈ Join     ⚠ |-----------------------------------------------| Fill with     |
| 6 Σ Group    ○ | 1       West        France       1 250.00     | (•) Value     |
|                | 2       North       Unknown        310.50     | [ Unknown   ] |
|                | 3       West        Spain          980.00     | ( ) Previous  |
| + Add step     | …                                             | ( ) Mean      |
+----------------+-----------------------------------------------+---------------+
| Step 5 failed: column "customer_id" not found · 9,988 rows · 4 columns         |
+--------------------------------------------------------------------------------+
```

**Left — step list**
- Each step: number, type icon, name (editable), one-line summary on hover, status icon
  (✓ ok, ⚠ failed, ○ not evaluated, ⊘ disabled).
- Click selects the step: the preview shows the data after that step and the right panel shows its form.
- Drag to reorder; menu: Rename, Duplicate, Disable, Insert step before, Delete.
- With several inputs, a `Flow` toggle above the list switches to a graph view (`FR-PREP-029`).

**Centre — preview**
- Data grid with type icon and profile bar per column (`FR-PREP-025`): distribution, counts of
  empty and invalid values; click the bar for the full profile popover.
- The header shows which sample is used and lets the user change it (`FR-PREP-022`).
- Columns changed by the selected step are highlighted; added columns are marked "new".
- **Acting on the preview creates steps** (`FR-PREP-026`): column menu (rename, change type, remove,
  split, filter, sort, fill, replace…); selecting a cell value offers "Keep rows where…", "Remove
  rows where…", "Replace this value"; dragging a header reorders.

**Right — step configuration**
- Form of the selected step with the `Form | Split | Code` switch. In `Split`, the generated SQL
  is beside the form and both stay in sync.
- Form changes apply after 400 ms of inactivity; the preview refreshes.
- For SQL sources, a "Query sent to the source" link shows the pushed-down query (`FR-PREP-027`).

**Toolbar**
- Step menus by family (as in `FR-PREP-040`…`-048`); `</> Code` adds a code step (SQL or Python).
- `⚙ Params` opens recipe parameters (`FR-PREP-028`).

**Publish** runs the recipe on full data, with progress in the status bar, then opens the dataset
page. If a quality assertion fails (`FR-PREP-048`), publishing stops and the failing step is selected.

**States**
- New recipe: only the Source step; the centre shows the source preview and suggests "Click a
  column header to start cleaning".
- Failed step: error under the step and in the status bar, with a link that focuses the faulty
  field; later steps show ○.
- Source unreachable: the preview shows the last cached sample with a banner "Showing cached
  sample from 12 March — source unreachable".

## SCR-PREP-04 — Dataset page

**Purpose:** understand, govern and use a dataset. **Covers:** `FR-PREP-060`…`-069`, `FR-LIN`,
`FR-WS-040`.

```
+--------------------------------------------------------------------------+
| ▤ sales                                   ✓ Refreshed 2 h ago · 1.2 M rows |
| Cleaned sales orders, one row per order line.              #sales #gold  |
| [ Open in ▾ ] [ Create dashboard ] [ Train a model ] [ Edit recipe ] [ ⋯ ]|
+--------------------------------------------------------------------------+
| Overview | Columns | Refreshes | Lineage | Security | Used by            |
+--------------------------------------------------------------------------+
| (tab content)                                                            |
+--------------------------------------------------------------------------+
```

| Tab | Content |
|---|---|
| Overview | Data preview (grid, first rows, sortable and filterable on full data), description, owner, tags, storage mode (extract or live), size |
| Columns | One row per column: name, type, description (editable inline), profile, semantic type, `Sensitive` toggle (`FR-PREP-068`) |
| Refreshes | Schedule summary with `Edit schedule`; history table: start, duration, rows, status, error; `Refresh now`; incremental refresh settings (`FR-PREP-064`, `-065`) |
| Lineage | `SCR-SHELL-08` centred on this dataset |
| Security | Row-level security rules (`SCR-ADM-02`); "access through documents" toggle (`FR-WS-035`); who can access |
| Used by | Models, documents and experiments that use the dataset |

- `Open in ▾`: Sheet, Notebook. `⋯`: Export (CSV, Excel, Parquet), Share, Move, Delete.
- Viewers see Overview, Columns and Used by only; no recipe or security actions.
- A failed last refresh shows a danger banner with the error and `Retry`; data shown is the last
  successful extract, with its date.

## SCR-MODEL-01 — Data model editor

**Purpose:** relate datasets and define shared calculations. **Covers:** `FR-MODEL-001`…`-021`.
Uses the editor frame.

```
+--------------------------------------------------------------------------------+
| ← | Sales model ✎ | Published · unpublished changes  (AM) | 💬 | ⟲ | Share | Publish |
+--------------------------------------------------------------------------------+
| + Add dataset | + Measure | + Calculated column | + Hierarchy | Date table | Fit |
+---------------+------------------------------------------------+---------------+
| FIELDS        |   +-------------+  1        * +-------------+  | Relationship  |
| [ Search… ]   |   | customers   |-------------| orders      |  |               |
| ▾ customers   |   | 🔑 id       |             | # id        |  | customers.id  |
|   A name      |   | A name      |             | # customer… |  |   1 ─── *     |
|   A region    |   | A region    |             | 📅 date     |  | orders.cust…  |
| ▾ orders      |   +-------------+             | # amount    |  |               |
|   # amount    |                               +------+------+  | Cardinality   |
|   📅 date     |                                    * |         | [ One to many▾]|
| ▾ Measures    |                               +------+------+  | ☑ Active      |
|   Σ Total rev.|                               | 📅 calendar |  |               |
|   Σ Rev. vs LY|                               +-------------+  | ✓ Verified on |
|               |                                                |   data        |
+---------------+------------------------------------------------+---------------+
| 3 datasets · 2 relationships · 2 measures                                      |
+--------------------------------------------------------------------------------+
```

- **Diagram:** one box per dataset (movable, collapsible); lines show cardinality at each end;
  inactive relationships are dashed. Create a relationship by dragging a column to another, or with
  Enter on a column then choosing the target (keyboard path).
- **Proposals:** after adding a dataset, a banner lists proposed relationships with `Accept` /
  `Dismiss` each (`FR-MODEL-005`).
- **Validation:** a relationship whose cardinality does not hold on the data shows ⚠ with the
  count of offending keys; an ambiguous path is refused with an explanation (`FR-MODEL-007`).
- **Left — fields:** datasets with columns, then measures in folders. Selecting an item shows its
  properties on the right (display name, description, format, default aggregation, semantic type,
  hidden — `FR-MODEL-014`, `-015`).
- **Tabs above the main area** (not drawn): `Diagram` · `Data` (grid of the selected dataset with
  calculated columns) · `Measures` (table of all measures).

## SCR-MODEL-02 — Measure editor

**Purpose:** write and check a measure or calculated column. **Covers:** `FR-MODEL-010`…`-013`,
`FR-EXPR`.

```
+--------------------------------------------------------------------------+
| Measure                                                               ✕  |
| Name   [ Revenue vs last year      ]   Folder [ Revenue ▾ ]              |
| Language  ( Excel-like ) ( Python ) ( SQL )        Format [ 0.0 %    ▾ ] |
| +----------------------------------------------------------------------+ |
| | = DIVIDE( [Total revenue] - CALCULATE([Total revenue],               | |
| |           SAMEPERIODLASTYEAR(calendar[date])),                       | |
| |           CALCULATE([Total revenue], SAMEPERIODLASTYEAR(…)) )        | |
| +----------------------------------------------------------------------+ |
| ✓ Valid                                                                  |
| Preview by [ calendar.year ▾ ]                                           |
|   2022    —          2023   +12.4 %        2024   +8.1 %                 |
| Description [                                                          ] |
|                                                    [ Cancel ] [ Save ]   |
+--------------------------------------------------------------------------+
```

- The expression editor gives completion for functions, columns and measures, with signature and
  documentation (`FR-EXPR-010`).
- Errors are underlined at their position with the message below (`FR-EXPR-009`).
- Changing the language does not translate the expression; it asks to confirm clearing it, and
  shows a starter example in the new language.
- The preview recomputes 500 ms after the last valid edit; the breakdown column is the user's choice.
- For Python, a note says "Runs in the sandbox; slower than Excel-like and SQL expressions."
- Function names shown above (`DIVIDE`, `CALCULATE`, `SAMEPERIODLASTYEAR`) are illustrative; the
  function list is fixed in the API contracts phase (`FR-EXPR-004`).
