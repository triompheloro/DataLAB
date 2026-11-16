# Screens — Sheets and Dashboards (`SCR-SHEET`, `SCR-DASH`)

## SCR-SHEET-01 — Sheet editor, free grid

**Purpose:** spreadsheet work with formulas. **Covers:** `FR-SHEET-001`…`-046`. Uses the editor
frame; the left panel is closed by default.

```
+--------------------------------------------------------------------------------+
| ← | Budget 2025 ✎ | Saved                        (AM)(MB) | 💬 | ⟲ | Share | ⋯ |
+--------------------------------------------------------------------------------+
| ↶ ↷ | Inter ▾ 12 ▾ | B I U | A▾ ▨▾ ▦▾ | ≡▾ ⤶ ⊞ | 123▾ % .0 .00 | ▽ ⇅ | Σ▾ | Insert ▾|
+--------------------------------------------------------------------------------+
| C4   ▾ | fx | =SUMIFS(sales[amount], sales[region], A4)                        |
+----+------------+------------+------------+------------+------------+----------+
|    |     A      |     B      |     C      |     D      |     E      |          |
+----+------------+------------+------------+------------+------------+ FORMAT   |
|  1 | Region     | Target     | Actual     | Gap        |            | (right   |
|  2 | North      |    120 000 |    131 400 |     11 400 |            |  panel,  |
|  3 | South      |     90 000 |     84 250 |     −5 750 |            |  opens   |
|  4 | West       |    150 000 | [  162 900]|     12 900 |            |  on      |
|  5 |            |            |            |            |            |  demand) |
+----+------------+------------+------------+------------+------------+----------+
| [ Budget ] [ sales ▤ ] [ Pivot 1 ] [ + ]                Sum 378 550 · Avg … · 3 |
+--------------------------------------------------------------------------------+
```

- **Toolbar groups, left to right:** undo/redo; font; style; colours and borders; alignment, wrap,
  merge; number format; filter and sort; functions; `Insert ▾` (chart, pivot table, table, dataset
  view, named range, comment).
- **Formula bar:** name box (cell or named range; typing a reference jumps to it), `fx` opens the
  function browser, expression input with completion. While editing, referenced ranges are outlined
  in matching colours.
- **Grid:** Excel selection and shortcuts (`FR-SHEET-002`); fill handle at the selection corner;
  row and column headers with resize, context menu (insert, delete, hide, group, freeze).
- **Errors:** error values in the cell with an explanation on hover and "Trace error" (`FR-SHEET-026`).
- **Tab bar:** tabs with a kind icon (free grid: none; dataset view: ▤; pivot: ⊞), `+` to add;
  context menu: rename, duplicate, colour, hide, protect, delete.
- **Status bar right:** statistics of the selection (`FR-SHEET-062`).
- **Collaboration:** other users' selections are outlined in their presence colour with their
  initials; a cell being edited by someone else shows their marker.
- **`⋯`:** Import, Export (xlsx, CSV, PDF), Print, Named ranges, Protect.
- **Import report** (`FR-SHEET-080`): after importing an `.xlsx`, a dismissible panel lists
  unsupported features found, by tab and cell.

## SCR-SHEET-02 — Dataset view tab

**Purpose:** work on a whole dataset as a grid, whatever its size. **Covers:** `FR-SHEET-060`…`-062`,
`-067`.

```
+--------------------------------------------------------------------------------+
| ▤ sales · 100,000,000 rows · refreshed 2 h ago   [ + Column ] [ Save as recipe ]|
+----+---------+-----------+--------------+------------+-----------------------+-+
|    | # id  ▽ | A region ▽| 📅 date    ▽ | # amount ▽ | ƒ margin            ▽ | |
+----+---------+-----------+--------------+------------+-----------------------+ |
|  1 | 1       | West      | 2024-01-03   |   1 250.00 |                 312.5 | |
|  2 | 2       | North     | 2024-01-03   |     310.50 |                  77.6 | |
+----+---------+-----------+--------------+------------+-----------------------+-+
| Filters: region = West ✕ · amount > 100 ✕                    3,412,008 rows    |
+--------------------------------------------------------------------------------+
```

- Columns are typed and named, not lettered. Cells are read-only; the header row is fixed.
- Sorting and filtering (header button ▽) apply to all rows through the engine. Active filters are
  listed as removable chips with the resulting row count.
- `+ Column` adds a calculated column with the expression input (`FR-SHEET-061`), marked ƒ.
- Scrolling loads rows on demand; the scrollbar covers the whole dataset and shows the row number
  while dragging.
- `Save as recipe` turns the current sort, filters and added columns into recipe steps (`FR-SHEET-067`).
- While a query runs, the previous rows stay visible, dimmed, with progress in the status bar.

## SCR-SHEET-03 — Pivot table

**Purpose:** cross-tabulate without code. **Covers:** `FR-SHEET-063`…`-066`.

```
+--------------------------------------------------+---------------------------+
|              | 2023       | 2024       | Total   | PIVOT          source ▾  |
| ▾ North      |    410 200 |    455 900 | 866 100 | [ Search fields… ]        |
|     Lille    |    180 000 |    201 300 | 381 300 | ▾ customers  ▾ orders     |
|     Rouen    |    230 200 |    254 600 | 484 800 | ▾ Measures                |
| ▸ South      |    390 000 |    372 400 | 762 400 |---------------------------|
| ▸ West       |    505 100 |    561 000 |1 066 100| Filters  [ channel ▾ ]    |
| Total        |  1 305 300 |  1 389 300 |2 694 600| Columns  [ year ]         |
|              |            |            |         | Rows     [ region ][ city ]|
|              |            |            |         | Values   [ Σ Total rev. ] |
+--------------------------------------------------+---------------------------+
```

- The right panel has the field list on top and four drop zones below. Fields are added by drag,
  by checkbox, or with the keyboard ("Add to ▸ Rows").
- A value pill's menu: aggregation, "Show as" (% of row, column, grand total), number format.
- Row and column headers expand and collapse; header menu: sort by value, subtotals on/off.
- Double-click on a value opens the underlying rows in a new dataset view tab (drill-through).

## SCR-DASH-01 — Dashboard editor

**Purpose:** build interactive pages by drag and drop. **Covers:** `FR-DASH-001`…`-028`,
`-040`…`-049`. Uses the editor frame.

```
+--------------------------------------------------------------------------------+
| ← | Q3 overview ✎ | Unpublished changes        (AM)(LW) | 💬 | ⟲ | Share | Publish |
+--------------------------------------------------------------------------------+
| + Visual ▾ | + Filter | T Text | ▭ Shape | 🖼 Image | Theme ▾ | 🖥 📱 | ▷ Preview   |
+-------------+-------------------------------------------------+----------------+
| FIELDS      | [ Region: All ▾ ] [ Date: This quarter ▾ ]      | VISUAL         |
| [ Search… ] | +---------------------+ +---------------------+ | ▮▮ ▁▃▅ ◔ ⠿ ▦ ⋯|
| ▾ customers | | Revenue by region   | | Revenue over time   | |----------------|
|   A region  | | ▇▇▇▇▇▇▇ West        | |        ╱╲    ╱      | | Data | Format  |
|   A city    | | ▇▇▇▇▇ North        ◀| |   ╱╲╱    ╲╱         | | Axis           |
| ▾ orders    | | ▇▇▇ South           | | ╱                   | | [ A region  ✕ ]|
|   # amount  | +---------------------+ +---------------------+ | Values         |
|   📅 date   | +----------+ +--------------------------------+ | [ Σ Total rev ✕]|
| ▾ Measures  | | 2.69 M   | | Table: top customers           | | Legend         |
|   Σ Total…  | | ▲ 8.1 %  | | …                              | | [ drop here   ]|
|   Σ Rev vs… | +----------+ +--------------------------------+ | Tooltip        |
| + New measure|                                                | [ drop here   ]|
+-------------+-------------------------------------------------+----------------+
| [ Overview ] [ Customers ] [ + ]                     12 visuals · 3 queries ⟳  |
+--------------------------------------------------------------------------------+
```

**Left — fields:** the model's datasets, columns and measures with type icons; search; `+ New
measure` opens `SCR-MODEL-02` and saves to the model (`FR-DASH-007`).

**Centre — canvas**
- Drag a field onto empty canvas: a new visual of a suitable type appears (`FR-DASH-004`). Drag
  onto a visual: drop targets for its roles light up.
- The selected visual has resize handles and a small floating bar: change type, focus mode, show
  as table, duplicate, comment, delete.
- Alignment guides and snapping when moving; arrow keys nudge; multi-selection shows align and
  distribute actions.
- Visuals show real data at all times (`FR-DASH-012`); a visual being queried keeps its previous
  drawing, dimmed, with a spinner in its corner.
- Filter controls sit in a filter bar at the top of the page by default and can be moved onto the canvas.

**Right — properties of the selection**
- Visual selected: type gallery at the top; `Data` tab with one drop zone per role (pills with
  aggregation and menu), sort, top-N, visual-level filters; `Format` tab grouped by part (title,
  axes, labels, legend, colours, reference lines).
- Nothing selected: page properties (size, background, page filters, cross-filtering matrix).
- Filter control selected: field, control type, default value, scope (`FR-DASH-041`).

**Toolbar:** `🖥 📱` switches between the wide and narrow layouts (`FR-DASH-011`); `▷ Preview` shows
the page as a viewer would see it, with a "view as" user picker for row-level security checks.

**Bottom:** page tabs (add, rename, duplicate, reorder, hide; mark as drill-through target).

**States**
- New dashboard: empty canvas with "Drag a field here, or choose a visual" and the field list open.
- Visual error (for example a removed column): the visual shows the message and "Fix in data panel".
- Visual with no data after filters: "No data for the current filters" inside the visual frame.

## SCR-DASH-02 — Dashboard viewer

**Purpose:** read, filter and explore. **Covers:** `FR-DASH-040`…`-049`, `-062`…`-066`.

```
+--------------------------------------------------------------------------------+
| ← Q3 overview ★      Overview | Customers       My views ▾  ⟳  ⤓  ⛶  [ Edit ] |
+--------------------------------------------------------------------------------+
| [ Region: West ▾ ] [ Date: This quarter ▾ ]                    Reset filters   |
| +---------------------+ +---------------------+                                |
| | Revenue by region   | | Revenue over time   |     Data refreshed 2 h ago     |
| | …                   | | …                   |                                |
+--------------------------------------------------------------------------------+
```

- No side panels. Top bar: back, title, favourite, page tabs, `My views ▾` (save current filters,
  switch, return to default — `FR-DASH-046`), refresh, export (PDF, PNG; per-visual data export in
  each visual's menu), full screen, and `Edit` for editors.
- Clicking a mark cross-filters the page; clicking empty space clears it. Selected marks stay at
  full opacity, others fade.
- A visual's menu (on hover or focus): Show as table, See rows, Drill through ▸, Export data,
  Focus mode, Comment.
- Hover or keyboard focus on a mark shows the tooltip; arrow keys move between marks.
- The filter state is in the URL; `Copy link` shares the current view (`FR-DASH-048`).
- Row-level security with no matching rule: each visual shows "You have no access to rows in this
  data. Contact the dataset owner."
- Narrow screens use the narrow layout if defined, otherwise visuals stack in reading order.
